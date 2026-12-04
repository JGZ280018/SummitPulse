# 🏔️ SummitPulse · 雪峰脉搏 — 高驰徒步能力分析与全球真实步道规划应用

支持 **Android 手机端 `.apk`**、**Windows 电脑桌面端 `.exe`** 及 **云端/本地 Web 多端部署** 的户外徒步分析与行程规划应用。

---

## 📦 安装包下载与使用

每次推送代码至 `main` 分支，GitHub Actions 流水线（[`.github/workflows/build-installers.yml`](.github/workflows/build-installers.yml)）会自动编译并签名发布安装包至仓库右侧 **Releases** 页面：

1. **📱 安卓手机端 (`SummitPulse-Android.apk`)**
   - 直接下载 `.apk` 安装至安卓手机（自带“雪山攀登者”应用图标）。
   - **内置端云混合双模引擎**：无需电脑开机或自建服务器，手机在户外 4G/5G 下即可直连高驰拉取手表最新轨迹、导入手机本地两步路/六只脚 `.gpx` 文件、查看真实步道高程与 Windy 风场雨雪天气；若在设置中填入云端服务器地址，还可开启多设备同步与 24 小时关屏 Google 日历定时刷新。
2. **💻 Windows 电脑端 (`SummitPulse-Windows.exe`)**
   - 双击免配置直接运行独立桌面窗口，内置完整本地数据库与 `APScheduler` 后台定时天气日历推送服务。

---

## ✨ 核心功能亮点

- **⌚ 高驰（COROS）双服直连与随时刷新**：自动兼容中国大陆服（`teamcnapi.coros.com`）与国际服（`teamapi.coros.com`），支持随时一键拉取最新手表运动记录与秒级 GPS 轨迹流。
- **🧭 免登录游客体验模式**：无需账号即可体验三档模拟体能与自定义参数测算，多用户与游客空间严格隔离。
- **📊 六维徒步能力评估模型**：综合单日耐力里程、垂直爬升与 VAM、陡下坡膝盖冲击负荷（`<= -8%` / `<= -15%`）、高海拔实测适应力、有氧心肺底座（`VO2Max`）与连续多日恢复力。
- **🗺️ 三位一体真实山野步道与 GPX 互导**：
  1. 内置中国及全球热门徒步国家 20 条经典路线的**真实山野步道坐标、营地/垭口航点与卫星高程（SRTM DEM）**；
  2. 接入 **OpenStreetMap / Waymarked Trails** 全球公开真实步道库在线检索与一键导入；
  3. 支持**导入本地 `.gpx` 轨迹文件**（如两步路、六只脚、AllTrails 导出），结合个人六维能力自动按天切分宿营点；支持**一键导出标准 `.gpx`** 发回高驰手表离线导航。
- **🌪️ Windy 动态山区气象 + ECMWF 高山预报**：路线与计划内嵌 Windy 实时阵风风场、降雨雷暴、降雪积雪、云底高度图层与多日气象条，同时支持可选配置 Windy Point Forecast API Key。
- **📅 Google 日历登录关联 + Schedule 定时天气同步**：支持立即推送行程并每日定时自动刷新最新山区天气（或逐日推送 / 自定义单次定时推送），同时提供免配置 `.ics` 动态订阅与一键添加网页日历兜底。

---

## 🚀 开发者本地运行与云部署

```powershell
# 本地启动 Web 服务
powershell -ExecutionPolicy Bypass -File .\scripts\start_local.ps1

# 开启免费 Cloudflare 公网 HTTPS 穿透
powershell -ExecutionPolicy Bypass -File .\scripts\start_public.ps1
```

云端 24 小时托管可直接通过项目根目录 `Dockerfile` 与 `render.yaml` 部署至 Render / Railway。
