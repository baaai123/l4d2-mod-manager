# L4D2 Mod Manager · 求生之路2 模组管理器

一个本地桌面管理器（Python + PySide6），针对 `D:\game\l4d2` 整合包设计，核心是：

**独立仓库隔离 + 备份/硬链接部署 + 倒排索引查冲突**

## 功能

### 三个目录差异化管理

| 类别 | 实际加载机制 | 管理器策略 |
|---|---|---|
| **Addons (VPK)** | 游戏读取 `left4dead2/addonlist.txt` 中的 `"1"`/`"0"` 决定是否加载 addons 下的 VPK（工坊位于 `addons/workshop/`，键为 `workshop\数字.vpk`） | 启用时硬链接 VPK 到 `left4dead2/addons/` 并写入 addonlist `1`；停用时移除链接并写 `0`；保留未托管的工坊条目不动；支持调整加载顺序（排位靠后优先覆盖）；本地 addonlist 键为 `文件名.vpk` |
| **Media (.bik 主页视频)** | 游戏直接读取 `left4dead2/media/` 下的视频文件 | 首次覆盖原版前自动备份到 `data/backup/media/`；按槽位（`l4d2_background01.bik` → `background01` 等）互斥，同一槽位只允许一个模组生效；停用时按 Manifest 删除部署文件并还原原版备份 |
| **Sound (.wav/.mp3 语音)** | 散装音频覆盖 `left4dead2/sound/` 下的相对路径 | 同样先备份原版到 `data/backup/sound/`，按相对路径部署，每个模组记录部署 Manifest（`data/deployed/sound/<id>.json`），停用时精准清理并还原原版；界面提供 `snd_rebuildaudiocache` 重建缓存指引（解决散装语音时长不一致导致的刺啦爆音） |

- 同一分区优先使用**硬链接**（免管理员、不占双倍空间、秒级切换）；跨分区或文件系统不支持时自动回退为复制。
- 独立的 Mod 仓库位于 `manager/data/repository/<类别>/<模组id>/`，保留 `payload/` 和 `mod.json`。导入整合包默认用硬链接（零额外占用），不移动原文件。
- 原版备份位于 `manager/data/backup/<类别>/<相对路径>`。
- 部署清单位于 `manager/data/deployed/<类别>/<模组id>.json`。
- “全部停用并还原原版”会撤销所有已启用的管理模组并还原备份。

### 冲突检测（倒排索引）

- 只解析 VPK 目录树（VPK v1/v2），不解包文件体；扫描 274 个 VPK 约 1 秒级。
- 全部统一为 **小写 + 正斜杠** 的 game-relative 路径：
  - VPK 内部路径原样归一化（如 `models/weapons/...`）
  - media 散文件 → `media/<相对路径>`
  - sound 散文件 → `sound/<相对路径>`
- 白名单忽略根目录 `addoninfo.txt`、`addonimage.jpg/png/bmp/vtf`，避免假冲突。
- 自动分类：模型 (`models/`)、贴图/材质 (`materials/`)、脚本 (`scripts/`、`resource/`)、音效/语音 (`sound/`)、媒体 (`media/`)、粒子 (`particles/`)、地图 (`maps/`)、其他。
- 标记“已启用模组之间的冲突”与“内容相同重复”（CRC/大小一致）；按启用/加载顺序指出当前覆盖者（排位靠后者覆盖靠前者）。
- 同时扫描游戏 `addons/` 与 `addons/workshop/` 中未托管的现有 VPK 参与冲突判断。

### 内容预览

- **Addons**：解析 `addoninfo.txt`（标题/作者/简介/版本），显示封面（VPK 内 `addonimage.*` 或同名 `.jpg` 侧车图）；树状浏览内部文件并标红冲突项；支持：
  - 文本源码：`.txt/.vmt/.nut/.cfg/.json/.xml/.ini/.vdf/...`
  - 图片与贴图：`.jpg/.png/.bmp` 和 `.vtf`（通过 `srctools.vtf` 解码，含 DXT）
  - 音频：`.wav/.mp3/.ogg`（`QMediaPlayer` 从内存 `QBuffer` 播放，不落临时文件；显示采样率/声道/位深/时长）
  - 3D `.mdl` 不内置预览，显示提示（可外部 HLMV 打开）
- **Media**：`ffprobe`（缺失时自动改用 ffmpeg 解析）读取分辨率/时长/编码；`ffmpeg` 抽帧缩略图；点击“在管理器内播放”用 ffmpeg 解码为 RGB 帧流实时播放。
- **Sound**：过滤/浏览散装音频文件，试听并显示音频参数和 `sound.cache` 重建提示。
- **预览依赖随环境自动安装**：`requirements.txt` 包含 `imageio-ffmpeg`，即使用户系统 PATH 没有 FFmpeg，Bink 缩略图/播放也可用（`run.bat` / `run.sh` 首次自动安装）；部署页有“预览依赖自检”。其余查看器内置：文本、图片/VTF（srctools）、音频（QtMultimedia）。
- **外部查看器**：选中文件后点右上方“用系统程序打开”，VPK 内文件会先提取到 `data/external_preview/<mod_id>/<相对路径>` 再交给系统关联程序（模型 `.mdl` 等非内置预览类型可用）。
- **3D 模型查看器（可选安装）**：部署页提供 **“安装模型查看器 (HLMV)…”**。管理器不会把 HLMV 打包进来（分发限制）：对话框会引导通过 Steam 安装免费工具 **Source SDK Base 2013 Multiplayer (AppID 243750)**，或手动选择已有的 `hlmv.exe`，并自动检测 Steam 库中的 `hlmv.exe` 路径保存到配置。选中 `.mdl` 后出现“用 HLMV 打开模型”按钮，会自动把同名 `.mdl/.vvd/.dx90.vtx/.vtx/.phy` 提取到 `data/model_preview/<mod_id>/` 并以 `-game <left4dead2>` 调用 HLMV；材质显示不全时需先在管理器启用对应 VPK。
- 预览区路径显示改为“文件名加粗 + 灰色父目录可折行”，并限制标签/分割线最小宽度，不再挤压文件树。

### 模组分类（按整合包文件夹，支持多层）

- 左侧 **分类树**（无限层级）自动按整合包目录归类：
  - `新建文件夹/<分类>/<子目录>/…` → 多级分类，例如 `武器/M4`、`地图/自定义`。
  - 人物会自动按文件名识别 8 个角色放到第二层：`人物/Bill`、`人物/Coach`、`人物/Ellis`、`人物/Francis`、`人物/Louis`、`人物/Nick`、`人物/Rochelle`、`人物/Zoey`；`人物/八人包/【Hikarun】求生之路-GMOD/替换bill.vpk` → `人物/Bill/八人包/Hikarun`；非角色类人物特效归入 `人物/通用`。
  - 特感按文件名识别：`特感/Boomer`、`/Charger`、`/Hunter`、`/Jockey`、`/Smoker`、`/Spitter`、`/Tank`、`/Witch`、`/高亮`。
  - 根目录 `特感*.vpk` 归入“特感”，`海报.vpk` 归入“加载”；media/sound 分别为“Media 主页视频”“Sound 语音”；其余为“未分类”。
- 每个分类节点显示包含的子项数量；点击任意层级（包括只有 1 个模组的分类）都会刷新列表并自动选中、显示该模组（修复了单行分类不触发 selectionChanged 的 bug）。
- 详情卡新增 **“设置分类…”** 按钮：手动输入多级分类（用 `/` 分隔，如 `人物/Bill`），保存到 `mod.json` 并标记 `category_manual`，后续自动迁移不会覆盖手动分类。
- 旧仓库首次加载时自动按新规则重建多级分类并写回 `mod.json`；搜索支持完整分类路径。

### 开发者模式

- 顶部 **“开发者模式”** 开关（默认关闭，配置写入 `config.json` 的 `dev_mode`）。
- **关闭（普通玩家）**：隐藏内部文件树、路径过滤栏、“此模组冲突”标签页与 ID 等调试信息；右侧只显示“内容预览”下拉框（自动列出图片/VTF/音频/视频/.mdl 等可预览内容并自动预览第一个），信息卡保留封面、分类、作者、简介、启用按钮。
- **开启（开发者）**：恢复完整文件树、冲突标红、文本源码/脚本预览、路径过滤、VPK 文件名/ID 等全部信息。

### 原版基准与换装覆盖率雷达

- **原版索引**（`vanilla.py`）：按引擎优先级扫描 `update/pak01_dir.vpk` → `left4dead2_dlc3` → `dlc2` → `dlc1` → `left4dead2/pak01_dir.vpk`，并叠加原版散装 `media/` 与 `sound/`；缓存到 `data/vanilla_index.json`（根据源文件/目录 mtime、size 自动失效重建）。
- 分卷 VPK 提取修好了 `archive_index == 0` 被误判为内联数据的问题：`pak01_dir.vpk` 目录树里的 `preload_bytes` 会与 `pak01_NNN.vpk` 对应 offset 的数据拼接，测试用真实游戏条目校验 CRC 通过。
- **覆盖率雷达页**：
  - 顶部总进度条 + 各分组进度（生还者 / 特感 / 主武器 / 副武器 / 近战武器 / 医疗与投掷物 / 过场海报 / 手电筒 / 主菜单/主页）。
  - 75 个语义条目、多槽位卡片墙（模型 / 第一人称手臂 / 头像HUD / 语音 / 第三人称模型 / 音效 / HUD图标 / 海报 / 光斑 / 主菜单图 / 主页视频…），内置 `catalog.json`（含 8 名生还者、8 种特感、主副武器、13 种近战、医疗投掷物、15 个加载海报等）。
  - 绿色=已覆盖（显示覆盖者 Mod），橙色=多 Mod 冲突（显示主覆盖者 +N），灰色=未覆盖；点击槽位底部显示路径/覆盖者，并提供 **“在仓库里搜可用 Mod”** 和 **“直接制作替换 Mod”**（跳转 VTF 工作台并自动载入靶点）。
  - 同时计算文件级集合：已启用路径 ∩ 原版路径（精确覆盖 + 最终覆盖者）、已启用 − 原版（模组新增）、原版 − 已启用（未覆盖数）。

### 制作工坊（内置轻量工坊）

**平面贴图替换 (VTF)**
- 选靶点：预设模板下拉（加载海报/头像/手电筒/医疗包图标/主菜单背景）、从原版索引搜索任意 `.vtf`、或从仓库模组 VPK 里选 `.vtf` 二改（生成同路径高优先级补丁 VPK，不破坏原 Mod）。
- 自动提取原版/来源模组 VTF 并解码预览，显示原尺寸/版本/格式/标志；**“导出原图 PNG 模板并打开”** 后用 PS/画图/GIMP 编辑保存，`QFileSystemWatcher` 自动热重载预览。
- 导入 PNG/JPG/WebP/BMP/TGA，支持 **居中留边 / 裁切铺满 / 拉伸** 三种适配与 2 的幂次方自动/指定分辨率；手电筒靶点自动建议四周 8px 黑边。
- VTF 编码限制 7.4/7.2；格式自动规则：UI/HUD/vgui 优先 `BGRA8888` 无损、带透明 `DXT5`、不透明 `DXT1`；默认勾选 `NO_MIP + CLAMP_S + CLAMP_T`，可手动改。
- 一键生成标准 `addoninfo.txt` + `addonimage.jpg` + 目标路径 `.vtf` 的 VPK，自动导入仓库、写入多级分类 `制作/贴图` 并启用。

**语音/音效替换 (WAV)**
- 选择 mp3/flac/ogg/wav 与目标 `.wav`（可原版索引或仓库模组选取作为参考），FFmpeg 转为 PCM 16-bit / 44100 Hz WAV，声道自动对齐原版（可手动 mono/stereo）。
- 与原版时长比较，差距 >0.08s 给出 `snd_rebuildaudiocache` 爆音预警；一键打包 VPK 入库/启用。

**材质属性微调 (VMT)**
- 载入原版/仓库 `.vmt` 或粘贴文本，提供开关：`$selfillum 1` 自发光、移除 `$envmap` 去反光、`$phong 0` 关高光、`$color2` 染色；一键打包高优先级 VPK 并启用。

**主页视频 (Bink)**
- 仅提供说明与 RAD Video Tools 官网入口（FFmpeg 只能解码 `.bik`，Bink 编码为商业专有，不能通过 FFmpeg 生成 `.bik`）。

### 工程架构与体验

- **Domain / UI 解耦**：`core.py` 作为兼容门面，业务拆分到 `constants.py`、`models.py`、`classifier.py`、`config.py`、`repository.py`、`conflict.py`、`deployer.py`、`model_viewer.py`；业务层不导入任何 PySide6。
- **异步任务**：导入、VPK 扫描、冲突全量重算、原版覆盖率扫描、VTF 解码/编码、FFmpeg 抽帧/缩略图、音频转码、Studio 打包和部署切换均通过 `ui/workers.py` 的 `QThread` 执行；状态栏显示进度并阻止重复/并发冲突操作。
- **原子 IO 与回滚**：JSON/addonlist/复制写入使用同目录临时文件 + `os.replace`；硬链接优先采用“临时硬链接 + 原子替换”，不再先删除目标；media/sound 部署失败自动回滚已写入文件；还原失败保留 Manifest 并可重试。
- **日志**：运行日志写入 `data/logs/manager.log`（1 MB 轮转，保留 3 份），关键导入/部署/还原/错误路径均有记录。
- **桌面 UI**：`ui/theme.py` 集中管理深灰设计令牌与 Qt 原生 QSS；`ui/icons.py` 使用离线 Lucide 风格 SVG（1.75px 描边）并通过 `QSvgRenderer` 按状态着色；`ui/pages/__init__.py` 的 `PAGE_SPECS` 支持新增独立导航页而无需改动主框架。

验证：
```bash
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py' -v
QT_QPA_PLATFORM=offscreen PYTHONPATH=. python tests/gui_smoke.py
```

## 运行

### Windows

双击 `run.bat`。首次会自动创建 `.venv` 并安装 `requirements.txt`（PySide6、Pillow、srctools）。需要 Python 3.10+；Bink 视频预览需要系统安装 FFmpeg 并加入 PATH（无 FFmpeg 时其余功能正常）。

### WSL / Linux

```bash
./run.sh
# 或使用已有环境：
PYTHONPATH=. python main.py
```

命令行参数：
- `--data-dir DIR`：指定数据目录（默认 `manager/data`）
- `--game-root DIR`：指定 `left4dead2` 目录（默认自动探测 `D:\steam\steamapps\common\Left 4 Dead 2\left4dead2` 等）
- `--pack-root DIR`：整合包根目录（默认自动探测 manager 上级目录 `D:\game\l4d2`）
- `--import-pack`：启动时先导入整合包（与 GUI“导入整合包…”相同）

## 使用流程

1. 双击 `run.bat` 启动。
2. 确认顶部“游戏目录”指向 `...\Left 4 Dead 2\left4dead2`（不对就点“设置游戏目录…”）。
3. 点击 **导入整合包…**，选择 `D:\game\l4d2`（自动导入 media、sound 和所有 VPK，硬链接不占额外空间；重复点击不会重复导入）。
4. 在“模组库”按类型/搜索筛选，勾选启用；冲突项会标红，勾选“仅显示有冲突”。
5. 在“冲突中心”查看冲突路径、涉及模组、启用状态和覆盖者，可搜索/按分类/仅启用冲突过滤。
6. 选中模组后在右侧查看封面、内部文件树并预览文本/VTF/音频/Bink 视频。
7. 需要还原时在“部署与还原”点“全部停用并还原原版”。

## 已知边界

- L4D2 没有插件式 `addons/` 加载器接口，本工具通过 `addonlist.txt` + VPK 文件链接模拟正统启用/禁用/排序；请勿在管理器外同时改动 addons 目录。
- addons 的“谁覆盖谁”按本工具 addonlist 中的排序展示（排在后面视为覆盖者）；具体引擎挂载优先级可能受游戏内部影响，冲突提示以路径重复为准。
- 散装 sound 文件数量可能很多（整合包 1.7 万文件），首次导入会创建硬链接需数秒，界面提供进度提示。
- 安装/启用 media、sound 模组时若与已启用模组路径或槽位冲突，会阻止部署并提示先停用对方，以避免不可逆覆盖。
- 3D `.mdl` 预览未实现（按设计跳过）。
- 音效时长与 `sound.cache`：管理器仅提供重建缓存指引，不会自动调用游戏重建。

## 目录结构

```
manager/
  main.py                   # 入口（保留 --data-dir/--game-root/--pack-root/--import-pack）
  run.bat / run.sh          # 启动脚本
  requirements.txt
  l4d2_manager/
    constants.py            # 分类/路径/元数据白名单/支持后缀等常量
    errors.py               # ManagerError / ConflictError
    logging_utils.py        # data/logs/manager.log 轮转日志
    models.py               # ModItem、冲突类型、原子写入/复制
    classifier.py           # 分类推断、冲突路径归类、media 槽位
    config.py               # config.json、游戏/Steam/HLMV 探测
    repository.py           # 仓库隔离与导入（硬链接/复制原子写入）
    conflict.py             # 倒排索引与冲突分析
    deployer.py             # addonlist / 备份 / 硬链接部署事务与回滚
    model_viewer.py         # 模型依赖提取与 HLMV 启动
    core.py                 # ModManager 门面 + 旧导入路径兼容导出
    vpk.py                  # VPK v1/v2 目录解析 + v1 写入（测试/重打包）
    vdf.py                  # addoninfo VDF 解析 + addonlist 读写
    preview.py              # VTF/图片/音频信息、FFmpeg Bink 缩略图/帧流
    vanilla.py              # 原版 pak/散文件基准索引与缓存
    coverage.py             # 覆盖率雷达语义分析
    studio.py               # VTF/音频/VMT/Bink 制作工坊业务逻辑
    catalog.json            # 覆盖率语义目录与预设
    gui.py                  # 兼容入口：导出 ui.main_window.MainWindow
    ui/
      theme.py              # 设计令牌与 Qt 原生 QSS
      icons.py              # 离线 Lucide 风格 SVG 图标与着色
      workers.py            # QThread 任务/视频流后台线程
      formatting.py         # 尺寸/HTML/路径显示格式
      main_window.py        # 顶栏、导航壳、异步任务调度、状态栏
      widgets/              # PathCapsule/Card/委托/开关/音频控件
      dialogs/              # Bink 播放/HLMV 设置/路径选择弹窗
      pages/                # 模组库/冲突中心/覆盖率/制作工坊/部署页与 PAGE_SPECS
  tests/
    test_engine.py          # 核心单元/集成/回滚测试
    test_tools.py           # 工坊、原版索引与覆盖率测试
    gui_smoke.py            # 无头 GUI 冒烟测试（含异步与主题断言）
  data/                     # 首次运行创建：config/repository/backup/deployed/state
                            # 运行日志：data/logs/manager.log（轮转）
```

## 测试

```bash
PYTHONPATH=. python -m unittest tests.test_engine -v
QT_QPA_PLATFORM=offscreen PYTHONPATH=. python tests/gui_smoke.py
```
