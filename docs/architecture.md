# 架构与设备适配

```mermaid
flowchart LR
    UI["手机 / 桌面浏览器"] -->|HTTP| GW["gateway · Flask / Waitress"]
    GW -->|Unix socket| R["renderer · Gunicorn / LibreOffice / PyMuPDF"]
    GW -->|IPP · 0x0b / 0x8b| P["M148dw 打印"]
    GW -->|eSCL · 0x0c / 0x8c| S["M148dw 扫描"]
    S -->|JPEG| GW
    GW -->|逐页响应| UI
    UI --> D["本地 JPG / PDF"]
```

## 模块职责

| 路径（相对 src/dongting） | 职责 |
| --- | --- |
| config.py、site.py | 校验部署参数，按运行地址生成二维码，提供本地品牌资源。 |
| gateway.py | 限制访问网段、Host 和跨站写请求，管理打印凭据、任务状态和暂存文档。 |
| renderer.py、media.py | 隔离文件转换、合版和灰度预览，维护纸张尺寸与自动双面能力。 |
| transport.py、printer.py | 处理 USB 批量传输、HTTP 帧、IPP 编解码、作业管理。 |
| scanner.py、scan_api.py | 校验 eSCL 参数，提交、拉取和释放扫描任务。 |
| templates/、static/ | 打印与扫描交互、下载和本地 PDF 封装。 |

## 打印

1. 浏览器向 `POST /api/upload` 提交单个文件（原始字节及 `Ext` 头）或一批图片（`multipart/form-data` 中重复的 `images` 字段）。总文件大小上限 200 MiB。网关通过 `/ipc/render.sock` 请求转换，离线容器无法访问 USB 或网络。转换服务检查图片数量（1 至 10 张）、扩展名和合计大小，按接收顺序逐张解码、转灰度并生成一个多页 PDF。追加时浏览器重新提交整组图片，成功后再释放原预览。
2. 网关在内存中保存转换结果，返回随机任务凭据。预览和提交共用排版函数。未提交的文档约 30 分钟后清理，显式移除会提前释放。
3. 按选定页码排版后检查 PDF 是否超过设备的 75 MB 上限，再执行 IPP Validate-Job。发送 Print-Job 前释放暂存内容，成功后只保留查询所需信息。回执丢失时不自动重新发送，避免重复耗纸。USB 断线后 gateway 会重建 libusb 上下文并重试 Validate-Job 等幂等请求，但绝不重放 Print-Job。

## 扫描

- `GET /api/scan` 返回可选尺寸、分辨率和是否要求口令。平板为 75 至 1200 dpi，进纸器为 75 至 300 dpi。具体档位以设备配置为准。
- `POST /api/scan` 以 JSON 接收 source、mode、size、dpi。第一条请求创建 eSCL 任务并取回 JPEG。网关仅接受设备返回的本机任务路径，不连接外部地址。设备预热可能返回 503，扫描头回位可能报告 Processing。只等待状态或重试读取，不重放创建任务请求。
- 连续进纸通过响应头 `X-Scan-Token` 传递一次性凭据。下一次 POST 提交 token 获取下一页，或附带 `stop: true` 停止。返回 204 表示已结束。90 秒内未继续时清理挂起的进纸任务。
- 图片在当前浏览器标签页以 Blob 保存。PDF 通过 JPEG 帧头取得尺寸和通道数，用 dpi 换算页面尺寸，以 DCTDecode 流直接嵌入图像。每组达到 50 页或累计 180 MiB 后停止追加。下载后可清空当前组。

## 约束

网关只运行一个进程。USB 通道锁、扫描任务和打印凭据都在进程内。不要直接增加网关副本。独立的渲染进程可并行处理文件。添加其他打印机前需核对设备标识、USB 端点、IPP 属性以及 eSCL 能力，补充模拟与实机验收。

容器内没有 `/run/udev/control`，且 `/dev` 是 tmpfs，libudev 会禁用 udev 热插拔监听；libusb 的设备列表因此只在上下文初始化时扫描一次。USB 重新枚举后旧地址缓存会失效，transport.py 在发现设备缺失、过期句柄打开失败或 USB 连接错误时丢弃缓存上下文并重建，使下一次请求能看到新设备节点。并发请求通过代际标记共享同一次重建，旧代际的失败不会覆盖新上下文；重建期间仍在传输的请求由旧上下文完成。
