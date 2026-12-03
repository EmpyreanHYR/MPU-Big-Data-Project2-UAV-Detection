# WebUI 图片与视频检测

[打开在线 WebUI](https://yaoronghuang.top/MPU-Big-Data-Project2-UAV-Detection/webui/) · [直接访问云端服务](http://159.75.68.253:8503/webui/) · [原 HTML 汇报](https://yaoronghuang.top/MPU-Big-Data-Project2-UAV-Detection/presentation/)

## 在线访问

云端端口首页现提供与 Pages 相同的项目导航：[云端首页](http://159.75.68.253:8503/)；`/webui/` 打开检测工作台，`/presentation/` 打开完整汇报。

GitHub Pages 首页提供检测工作台和课程汇报两个入口。`/webui/` 整页跳转到现有云端服务；`/presentation/` 保留原来的幻灯片及 PyQt 演示视频。旧页面展示本地应用的录像，不会启动访问者电脑上的 PyQt 程序。

Pages 只托管 HTML、CSS 和 JavaScript，不能运行本项目的 Python 推理服务。当前检测服务使用 HTTP，因此采用整页跳转；不在 HTTPS Pages 中嵌入 HTTP 页面或跨域调用检测 API。实际检测依赖云服务器在线；HAILO10H 还依赖树莓派、设备及私有网络连接。2026年12月2日发布前健康检查中，CPU 已就绪、HAILO10H 已连接；这不是新的精度或速度评测。

进入工作台后，选择识别设备、样例或本地图片／视频，点击“开始检测”。视频支持暂停、恢复和停止，结果可导出 JSON 或保存当前帧图片，画面支持悬停3倍放大。H10 的置信度下限为0.25；连接失败会报错，不会自动改用 CPU。JSON 记录实际后端及 `H10_used`。

## 代码与独立部署

- [web_demo.py](../scripts/deployment/web_demo.py)：FastAPI、ONNX Runtime CPU 推理与 H10 转发。
- [web_ui/](../scripts/deployment/web_ui/)：HTML、CSS 和原生 JavaScript 前端，由上述服务同源提供。
- [serve_web_h10.py](../scripts/deployment/serve_web_h10.py)：私有网络内带令牌的 H10 桥接服务，逐请求获取并释放设备锁。
- [website/](../website/)：GitHub Pages 项目首页和 WebUI 跳转入口。

在自己的部署主机使用 Python3.10+ 安装运行依赖；Mac 仅用于源码维护，本项目的模型加载和推理由部署主机执行：

```sh
python3 -m pip install -e '.[web]'
export UAV_ONNX_MODEL=/path/to/verified/model.onnx
# 可选：样例目录内放置 manifest.json 和已获使用许可的样例图片。
export UAV_DEMO_SAMPLES=/path/to/samples
python3 -m uvicorn web_demo:app --app-dir scripts/deployment --host 127.0.0.1 --port 8503
```

在服务器配置环境中指定 `UAV_H10_URL` 和 `UAV_H10_TOKEN` 以连接已部署的 H10 桥接服务；两项均只在服务器保存。树莓派上的桥接入口要求 `PINP2_GUI_TOKEN`、模型目录和两把已有共享硬件锁，参数见 `python3 scripts/deployment/serve_web_h10.py --help`；模型下载与 HailoRT 条件见[GUI复现指南](GUI_REPRODUCIBILITY.md)。CPU 使用发布的最终 ONNX；H10 校验固定 HEF 身份并沿用现有后处理。权重、样例、令牌和私有连接配置不随源代码上传。

样例清单格式：

```json
{"samples": [{"id": "example", "title": "红外样例", "filename": "example.jpg"}]}
```

`GET /api/health` 查看 CPU 服务及模型哈希，`GET /api/backends` 查看设备状态。后端路由测试使用模拟会话，不加载模型：

```sh
python3 -m pip install fastapi httpx numpy pillow
python3 -m unittest discover -s tests -p test_web_demo_backends.py
```

推送 `website/`、`presentation/` 或 Pages 工作流的修改到 main 后，GitHub Actions 自动重新发布静态站点。后续更换服务器时，更新 `website/webui/index.html` 的跳转目标与本页直达链接。单独更新仓库源码不会自动更新独立云端服务。
