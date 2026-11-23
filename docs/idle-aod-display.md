# ThinkSmart View AOD 环境屏与整点语音报时

本文记录 ThinkSmart View 空闲环境屏（Always-On Display，AOD）、自动亮度、夜间遮罩、整点语音报时及设置中心的实现方式，同时整理落地过程中遇到的问题和规避方法。

## 目标与边界

这套功能解决的是“空闲后仍需要看到时间”的屏幕状态，不等同于真正关闭显示：

- 正常使用结束后自动进入低亮度 AOD。
- AOD 只显示时钟和必要日期，不显示完整桌面。
- WebKit 在 AOD 下保持运行，因此时钟持续刷新。
- AOD 和低亮度页面跟随 ALS 自动调整背光。
- 触摸、语音、接近和加速度唤醒都能退出 AOD。
- 整点在设定时段内播放本地钟声，可选语音播报“现在时间 X 点整”。
- 所有产品级配置留在 `thinksmart-view/device/` 套件中，不修改 `thinksmart-client` 主程序。

“常显时钟”和“完全熄屏”不能同时成立。本方案把状态拆成 `ACTIVE / AOD / OFF`，需要时钟时停留在 AOD；AOD 关闭后才进入真正的低背光冻结状态。

## 状态机

```text
ACTIVE
  │ 触摸、语音、音乐或投屏结束后，client 的 idle 计时到期
  ▼
AOD
  │ 全黑背景 + 时钟 + 日期；WebKit 不暂停
  │ ALS 每 3 秒调整一次 AOD 背光
  ▼
唤醒源：触摸 / 语音 / 接近 / 加速度
  └─ 返回 ACTIVE，并重置 idle 计时

AOD 开关关闭时
  └─ 沿用旧的真正熄屏：背光 10，WebKit SIGSTOP
```

屏幕状态文件：

```text
/run/user/1000/thinksmart-aod
```

文件存在表示处于 AOD。该文件由 `idle-blanker.py` 管理，接近和加速度守护进程也据此把 AOD 当作可唤醒状态。

## 核心组件

| 组件 | 作用 |
| --- | --- |
| `device/system/idle-blanker.py` | 唯一的背光所有者、ACTIVE/AOD/OFF 状态机、ALS/AOD 曲线、遮罩状态来源 |
| `device/monitor/home_overlay.js` | 全局 AOD 覆盖层、常显时钟、像素漂移、夜间遮罩、显示设置子页路由 |
| `device/monitor/settings.html` | 屏幕与亮度、常显时钟、整点报时、状态诊断设置中心 |
| `device/monitor/display.html` | 原有快速亮度弹窗，增加“更多设置”和回主页 |
| `device/monitor/thinksmart_display.py` | `display.json` 配置模型、校验、运行状态和设置 API |
| `device/home/thinksmart-home.py` | 整点检查、本地钟声、语音报时、试听接口 |
| `device/system/screen-wake-daemon.py` | AOD/熄屏下的触摸与加速度唤醒 |
| `device/system/vcnl4200-proximity-daemon.py` | AOD/熄屏下的接近唤醒 |
| `device/system/thinksmart-airplay.py` | 与 AOD 一致的背光百分比映射 |

## 设置入口

主页底部的“显示设置”快捷磁贴打开原有亮度弹窗，再点击“更多设置”进入完整设置中心。

```text
主页
└─ 显示设置
   ├─ 快速亮度
   └─ 更多设置
      ├─ 屏幕与亮度
      ├─ 常显时钟
      ├─ 整点报时
      └─ 状态与诊断
```

设置页顶部右侧、状态标签之前提供“回主页”按钮。该按钮与服务器监控页、留言板的按钮保持相同尺寸、圆角和图标风格。

## 配置文件

产品级设置保存在：

```text
/var/lib/thinksmart-monitor/display.json
```

示例：

```json
{
  "auto": true,
  "anchor": 25,
  "display": {
    "dim_veil": 25
  },
  "aod": {
    "enabled": true,
    "style": "minimal",
    "show_date": true,
    "show_weekday": true,
    "show_lunar": false,
    "show_seconds": false,
    "hour24": true,
    "pixel_shift": true,
    "max_level": 28
  },
  "chime": {
    "enabled": true,
    "start": "09:00",
    "end": "21:00",
    "weekdays": [1, 2, 3, 4, 5, 6, 7],
    "volume": 35,
    "mode": "voice",
    "media_policy": "skip"
  }
}
```

说明：

- `auto / anchor` 保留原有自动亮度兼容性。
- `display.dim_veil` 是低亮度和 AOD 使用的黑色遮罩强度，范围 0–60，默认 25。
- `aod.max_level` 是 AOD 背光上限，AOD 会根据 ALS 在 0 到该值之间调整。
- `aod.show_lunar` 为后续农历常显预留；当前版本不渲染农历。
- `chime.mode` 为 `chime` 或 `voice`。
- `chime.media_policy` 为 `skip` 或 `duck`。

进入 AOD 的空闲时长仍由 `thinksmart-client` 的屏幕自动关闭设置控制，状态在：

```text
/run/user/1000/thinksmart-screen.json
```

其中的 `idle` 为 0 表示永不息屏；大于 0 时，到达该秒数后进入 AOD。

## 自动亮度与夜间遮罩

最低背光从原来的 `1400` 下调到 `1250`。项目实测低于约 `1200` 时 WLED 可能接近熄灭，因此 `1250` 保留了少量安全余量。

```text
用户 0%   → 背光 1250
用户 100% → 背光 4095
真正熄屏  → 背光 10
```

仅继续压低背光会出现面板直接黑掉的风险。因此低亮度时增加一层不拦截触摸的遮罩：

```text
最终观感 = 背光 1250 × 页面内容亮度
```

遮罩规则：

- 普通页面亮度 `<= 12%` 时逐步增强。
- 亮度为 0 时使用完整的 `dim_veil` 强度。
- AOD 使用完整遮罩强度。
- 遮罩设置 `pointer-events: none`，不影响触摸、滑动和唤醒。

AOD 的最高背光默认是 28%，再经过 ALS 缩放，因此夜间会明显低于正常桌面亮度。

## AOD 时钟

`home_overlay.js` 在根 Kiosk 页面创建全局 `#tsAod` 层，因此无论当前位于主页、小智还是其他子页面，空闲后都能显示同一个常显时钟。

支持：

- 24/12 小时制。
- 日期和星期。
- 可选秒数。
- 超大精简、经典大字和翻页卡片三种风格，按 8 英寸屏、约 1.5 米观看距离放大。
- 每分钟轻微像素漂移，降低 LCD 固定画面的残影风险。
- AOD 时钟由根页面 JavaScript 更新，不依赖被覆盖的主页 iframe。

## AOD 唤醒

唤醒来源：

- 触摸：输入事件由 `idle-blanker.py` 捕获。
- 语音：client 的 hint `seq / hold` 变化时退出 AOD。
- 接近：VCNL4200 读取到阈值后清除 AOD 标志并恢复亮度。
- 加速度：屏幕唤醒守护进程检测到移动后唤醒。

设置页和 AOD 覆盖层通过监控服务请求唤醒：

```text
POST /api/display/wake
```

监控服务不能写 `/run/user/1000`，所以唤醒请求实际写到自己的可写状态目录：

```text
/var/lib/thinksmart-monitor/wake-request
```

`idle-blanker.py` 消费该文件后统一恢复 ACTIVE，并重置空闲计时。

## 整点语音报时

整点检查由 `thinksmart-home.py` 每秒执行。到达整点且符合星期、时段时：

1. 写入最近一次报时键，避免服务重启后同小时重复报时。
2. 检查通话、投屏或对讲状态，冲突时跳过。
3. 根据 `media_policy` 决定音乐播放时跳过或短暂压低。
4. 播放本地柔和钟声。
5. 如果 `mode=voice`，等待钟声结束后通过 `thinksmart-study` 的本地语音播报接口说：

```text
现在时间 17点整
```

该播报不经过大模型，不会写入聊天记录。语音服务不可用时，钟声仍会正常播放。

为避免“钟声结束、停顿一段、才出语音”，服务启动后会在后台预合成并缓存 24 条：

```text
现在时间 0点整
...
现在时间 23点整
```

语音请求在钟声尾段发出，正常缓存命中时可直接衔接。缓存接口：

```text
POST /api/voice/prepare
```

设置页“试听报时”调用：

```text
POST /api/display/chime/test
GET  /api/display/services
```

试听不会更新最近整点报时记录。

## 主要接口

```text
GET  /api/display
GET  /api/display/settings
POST /api/display/settings
POST /api/display/preview
POST /api/display/wake
POST /api/display/chime/test
```

`/api/display/settings` 分别接收 `display`、`aod` 和 `chime` 三个配置分区，并做服务端类型与范围校验。

## 问题与踩坑

### 1. 可见时钟与 `SIGSTOP` 冲突

旧实现把背光降到 10 后暂停 `WebKitWebProcess`，节省 CPU，但屏幕仍显示暂停前的时钟，造成“低亮度但时间冻结”。

AOD 要求时钟持续可见，因此 AOD 下不能暂停 WebKit。真正 OFF 仍保留旧的冻结逻辑。

### 2. `openSub()` 丢失 `/settings` 路径

服务器监控页预加载后，原代码把 `8092` 的所有页面都缓存成 `8092/` 同一个键。打开 `/settings` 时复用了服务器页面，结果只显示服务器监控。

修复：子页缓存键保留 `/settings`，与服务器监控根页面分开。

### 3. 设置 iframe 缺少 ready 握手

设置页返回 200 仍会显示“页面暂时无法打开”，因为它没有向父页面发送：

```js
{ ts: 'sub', cmd: 'ready' }
```

父页面据此认为加载超时。修复后由设置页在 DOM 脚本初始化完成时发送 ready。

### 4. WebKit 原生 `input[type=time]` 无法可靠弹出

触屏 Kiosk 下原生时间输入没有稳定的选择器。小时/分钟小下拉框虽然可用，但字体小、命中区域差，不适合墙挂设备。

最终改为大号时间按钮 + 自定义弹层：24 个小时按钮、分钟快捷网格、大号当前时间和明确的取消/确定按钮，不再依赖键盘或系统时间弹窗。

### 5. 监控服务无法写 `/run/user/1000`

`thinksmart-monitor.service` 使用 `ProtectSystem=strict`，AOD 唤醒请求写到 `/run/user/1000` 会报只读文件系统。

没有放宽整个 `/run`，而是把请求发到服务自己的 `StateDirectory`，由 `idle-blanker.py` 读取。

### 6. 唤醒后立即重新进入 AOD

原 `wake()` 只恢复亮度，没有重置 `last_input`。触摸路径后续会重置，所以旧问题不明显；新增按钮唤醒路径会立刻再次满足 idle 条件。

修复：所有唤醒源统一在 `wake()` 中重置 idle 起点和 timeout。

### 7. 接近守护进程只识别背光 10

原逻辑只在 `brightness <= 10` 时启用接近传感器。AOD 背光高于 10，会被误判为屏幕已开启，接近传感器因此关闭。

修复：接近和加速度守护进程同时检查 AOD 标志。

### 8. 最低亮度仍然偏亮

原软件最低值 `1400` 在夜间仍明显。最终采用：

- 硬件最低值降到 `1250`。
- 低亮度和 AOD 增加默认 25% 的页面遮罩。
- 遮罩强度可在设置中心调整。

这比继续压低背光安全，避免面板在 `~1200` 以下直接接近熄灭。

### 9. 重启 AirPlay 会破坏正在使用的麦克风 DSP

设备只允许底层 `q6asm` 采集路径进行一次可靠 prepare。`thinksmart-mic` 长期占用硬件 PCM；如果此时单独重启 `thinksmart-airplay.service`，AirPlay 可能重新打开 ALSA，触发：

```text
q6asm_dai_prepare: private data null or audio client freed
ASoC error (-22)
```

随后会出现：

- `thinksmart-mic: Device or resource busy`
- `pipewire-pulse` 反复段错误
- `thinksmart-client: audio is dead (no microphone block for 5 s)`
- 小麦无法唤醒

该 DSP 状态只有重启设备能可靠恢复。

部署或调试时不要在小麦麦克风运行时单独重启 AirPlay。必须重启音频链时，应重启整台设备，或按项目完整安装流程统一重启服务。

### 10. 语音报时与媒体冲突

语音报时继续使用项目已有的内部语音通道，并遵循以下顺序：

- 通话、对讲、AirPlay 中不播报。
- 音乐播放时按配置跳过或压低。
- 钟声先播放，再排队语音。
- 不调用大模型，不写聊天历史。

音乐压低已经接入 QQ 音乐服务的 `home` duck lease：配置 `media_policy=duck` 时，报时前压低音乐，语音结束后解除；配置 `skip` 时直接跳过。

### 11. Avahi 被 mask 导致 AirPlay 重试并破坏麦克风音频

设备镜像可能把以下两个单元指向 `/dev/null`：

- `avahi-daemon.service`
- `avahi-daemon.socket`

安装脚本过去只执行 `enable`，对 masked 服务无效且错误被忽略。随后 `thinksmart-airplay.py` 不断重启 `uxplay`，而 AirPlay 的 DNS-SD 注册持续失败。重试过程中可能抢占底层 ALSA/q6asm 资源，最终导致：

- `thinksmart-mic: Device or resource busy`
- `pipewire-pulse` 段错误重启
- `thinksmart-client: audio is dead ... exiting to be restarted`
- 小麦唤醒词完全失效

修复分两层：

- `install.sh` 同时执行 `systemctl unmask avahi-daemon.service avahi-daemon.socket`。
- AirPlay 守护进程在实际启动 `uxplay` 前检查 Avahi 状态；如果 uxplay 仍报 DNS-SD 注册失败，则永久暂停本次服务周期内的 AirPlay 启动，避免通过重试抢占麦克风音频。

如果已经出现 `q6asm-dai ... private data null` 或 `DSP returned error`，重启 AirPlay 或麦克风服务不能恢复，必须重启整台设备。

## 验证记录

设备实测：

| 项目 | 结果 |
| --- | --- |
| 最低档实际背光 | `1250 / 4095` |
| 夜间遮罩默认值 | `25%` |
| AOD 进入后背光 | 约 `1641`（暗环境） |
| AOD 下 WebKit | `SLl`，保持运行，不是 `T` 暂停 |
| AOD 唤醒后背光 | 约 `2286`，返回 ACTIVE |
| AOD 唤醒请求 | HTTP `200`，不会立即重新进入 AOD |
| 设置页 | `/settings` 返回 `200`，ready 握手正常 |
| 整点语音 | 成功排队“现在时间 16点整” |
| 试听报时 | HTTP `200`，钟声与语音链路成功 |
| 语音预缓存 | `24 / 24` 条整点短语已生成 |
| 后台服务诊断 | 15 项服务状态与重启次数可读取 |

回归覆盖：

- `device/tests/test_display_aod_20261123.py`
- `device/tests/test_r2_20261112.py` 中 AOD、夜间、温柔叫醒与触摸逻辑
- `device/tests/test_countdown_20261113.py` 中夜间唤醒亮度

## 部署与回滚

源码始终在 fork 仓库中修改。设备端只作为测试和安装环境：

```bash
git switch feature/idle-aod-display-settings
sudo bash device/install.sh
```

安装前建议备份：

```text
/home/ubuntu/thinksmart-view-backups/20261123-pre-aod.tar.gz
```

回滚时应重新部署上一个 Git 提交，而不是只改 `/usr/local` 下的安装文件。`display.json` 是运行时配置，更新程序不会覆盖它。

## 已知限制

- AOD 保留 WebKit 运行以换取可靠时钟刷新；设备没有电池，因此能耗可接受，但仍会带来少量 CPU 和发热。
- 语音报时依赖 `thinksmart-study` 的本地语音通道；不可用时自动保留钟声。
- `show_lunar` 已保留配置字段，但当前 AOD 尚未渲染农历。
- 本方案不调整接近传感器阈值；远距离人体经过仍受 VCNL4200 视场和灵敏度限制。
