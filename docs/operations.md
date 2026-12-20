# 运行与恢复

## 日常检查

```sh
docker compose ps
docker compose logs --tail 40
lsusb -d 03f0:ec2a
```

浏览器访问同一服务的 `/api/status` 查看实时设备状态。页面显示离线时，先检查供电、USB 线和设备节点的组权限，再确认没有别的 USB 桥接服务独占相同接口。网关不依赖 CUPS。

进纸器缺纸时先检查放置方向。扫描中途断开后，等待设备回位或任务超时再试。出现卡纸时按设备面板操作。已经下载的文件保留在客户端，未下载的页面不能从 NAS 找回。

## 升级与回退

更新前先保存本地的 `.env`、品牌资源和当前版本号。确认无人正在上传、打印或扫描。重启会清空内存任务，已经交给设备的打印任务可能继续。

```sh
git rev-parse HEAD
git pull --ff-only
docker compose build
docker compose up -d
docker compose ps
```

回退可检出之前记录的提交，再执行构建与启动命令。NAS 已有受信任的 Debian Bookworm 基础镜像时，可通过 `DT_BASE` 指定。自定义 `DT_MIRROR` 应同时提供 Debian 主仓库和对应的 `-security` 仓库。变更配置后执行 `docker compose up -d` 重新加载环境变量。

## 验收清单

1. 在桌面和手机宽度下打开网页，确认二维码指向自己的部署，且仅允许配置网段访问。
2. 用合成文档测试上传、页码、每面两页、双面选项和移除。确认设备状态可读。
3. 用非敏感原稿连续扫描彩色和灰度两页，验证翻页、JPG、双页 PDF 和清空。
4. 有进纸条件时再检查自动送纸、停止、缺纸和卡纸提示。模拟测试不能替代机械走纸测试。
