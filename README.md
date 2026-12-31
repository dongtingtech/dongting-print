# 东亭文印室 · Dongting Print

[![Test](https://github.com/dongtingtech/dongting-print/actions/workflows/ci.yml/badge.svg)](https://github.com/dongtingtech/dongting-print/actions/workflows/ci.yml)
[![MIT License](https://img.shields.io/badge/License-MIT-19594b.svg)](LICENSE)

把 USB 连接的 HP LaserJet Pro M148dw 接到 Linux NAS，手机和电脑即可在可信内网中打印、扫描。网页使用中文界面，无需客户端驱动。二维码、预览和文件转换均在本地完成。

| 功能 | 使用方式 |
| --- | --- |
| 打印 | 上传 PDF、Office、图片或文本，一次最多 5 个文档；微信内可从聊天记录导入。预览后设置页码、份数、合版、方向和单面或双面。 |
| 扫描 | 支持玻璃平板和单面自动进纸器。彩色或灰度，逐页预览、放大和删除。 |
| 下载 | 当前页保存为原始 JPG，所有保留页合并成 PDF，浏览器直接封装 JPEG，保留原分辨率。 |
| 设备 | 查看碳粉、硒鼓、当前纸型和队列，跟踪或取消当前打印任务。 |

## 界面预览

### 电脑端

点击截图可查看大图。打印时可拖入最多 5 个文档，或一组最多 10 张图片，再选择页码、合版和单双面。扫描时先选平板或进纸器，再设置色彩、尺寸和分辨率。

| 打印设置 | 扫描设置 |
| :---: | :---: |
| [![电脑端打印页，显示文件上传区、双面选项和耗材状态](docs/screenshots/print.png)](docs/screenshots/print.png) | [![电脑端扫描页，显示原稿放置提示和扫描参数](docs/screenshots/scan.png)](docs/screenshots/scan.png) |

### 手机端

点「选择文档」打开 PDF、Word、Excel、PPT 等文件，一次可选最多 5 个文档。点「相册/拍照」选择图片，一组最多 10 张、每张占一页，按一个文档计。可继续添加文档，或在图片组上点「添加图片」追加；列表可上移、下移和移除，自定义页码时每个文档分别填写。预览按合并后的页序显示，确认后合并为一次打印任务。

**从微信聊天记录导入**　在微信里打开页面时，会出现「从微信聊天记录导入」。点它调用微信自带的文件选择器：安卓微信选「聊天记录」即可挑选聊天里的文档，可分批导入，最多 5 个。网页不能直接读取聊天记录，只能调用微信提供的选择器；iOS 微信的选择器通常只提供相册、拍照和系统「文件」，请先在聊天中把文件保存到「文件」，再点「选择文档」选取，或点右上角「…」→「在浏览器打开」。展开「微信里找不到文档？」可查看分平台说明和「选择文档时显示所有文件」。

<p align="center">
  <img src="docs/screenshots/wechat-import.png" alt="微信内打开时显示从微信聊天记录导入入口" width="36%">
</p>

下图使用合成示例页演示。打印前可核对多文档列表、合并后的灰度预览和预计用纸量。扫描后可下载当前页 JPG，或继续扫描并合并为 PDF。

<p align="center">
  <img src="docs/screenshots/print-mobile.png" alt="手机端多文档列表、合并预览和预计用纸量" width="36%">
  &nbsp;&nbsp;
  <img src="docs/screenshots/scan-mobile.png" alt="手机端扫描预览及 PDF 和 JPG 下载按钮" width="36%">
</p>

## 快速部署

需要 Linux、Docker Engine 与 Compose v2 或更高版本。当前设备配置针对 USB ID 为 `03f0:ec2a` 的 M148dw，其他机型可能使用不同的 USB 接口和纸型。

```sh
git clone https://github.com/dongtingtech/dongting-print.git
cd dongting-print
lsusb -d 03f0:ec2a
cp .env.example .env
mkdir -p local/branding
```

将 `.env` 中的 `DT_HOST` 改为 NAS 的内网 IPv4 地址，`DT_LAN` 改为受信任网段。示例值为文档专用地址。根据 `ls -ln /dev/bus/usb/总线号/设备号` 的结果设置有读写权限的数字组号 `DT_LP_GID`。如需限制扫描，设置独立的 ASCII 口令 `DT_SCAN_PIN` 并重启网关。

```sh
docker compose config -q
docker compose up -d --build
docker compose ps
```

在浏览器打开 `http://<NAS 内网地址>:8888/`，右上角可查看二维码。直接进入扫描页可在网址末尾添加 `#scan`。Docker 服务随系统启动后，两个容器按 `restart: always` 策略恢复。

**使用边界**　服务使用 HTTP，默认允许受信网段内的用户直接操作设备，包括读取平板上的原稿。请及时取回原件，不要把服务映射到公网。可选口令不能提供传输加密。网关使用宿主网络，并挂载 USB 设备目录以便热插拔。部署前请阅读 [安全说明](SECURITY.md)。

## 日常使用

- **扫描**　原稿正面朝下放在玻璃平板上，默认 A4、彩色、300 dpi。扫描下一页会追加到本组。自动进纸时正面朝上，最多 50 页，支持本页结束后停止。高分辨率会占用更多内存。请在刷新或关闭页面前完成下载。
- **打印**　一次最多 5 个文档；每个文档最多 500 页，单次上传不超过 200 MiB（一组图片按一个文档计，最多 10 张）。可分别选择每个文档的页码，列表顺序即打印顺序；多个文档按顺序连续排版，2 页或 4 页合一可以跨文档合面，确认后合并为一个打印任务。单张图片最多 5000 万像素，较大的图片会自动缩小。打印机每次接收的排版 PDF 上限为 75 MB，超限时可减少页码或文档分批打印。Office 文档由 LibreOffice 排版，字体与分页可能存在差异。版式重要时建议先导出 PDF。A4、Letter、Legal 和 Foolscap 提供自动双面。
- **品牌**　可在 `local/branding/` 放置自己的 `logo.webp` 和 `guide.pdf`。后者存在时显示下载入口。二维码按部署地址动态生成，静态指引页应与实际地址保持一致。

## 维护入口

- [架构、数据流与设备适配](docs/architecture.md)
- [运行、升级和恢复](docs/operations.md)
- [贡献与本地测试](CONTRIBUTING.md)

公开仓库不含实际部署地址、私有品牌图片、二维码指引或真实扫描件。

## 许可证

项目代码和文档采用 [MIT 许可证](LICENSE)。随附的 Noto Serif CJK 字体子集遵循 [SIL Open Font License 1.1](src/dongting/static/font-license.txt)。
