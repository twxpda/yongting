# 第三方组件与许可

泳听本体以 **GPL-3.0-or-later** 发布。发布包内附带或链接了以下第三方组件，它们各自的许可证如下。

## 随发布包分发

### FFmpeg

- 组件：`bin/ffmpeg.exe`
- 来源：<https://www.gyan.dev/ffmpeg/builds/>（essentials 构建）
- 版本：9.x
- 许可证：**GPL-3.0-or-later**（该构建启用了 GPL 组件）
- 源码：<https://ffmpeg.org/download.html>、<https://git.ffmpeg.org/ffmpeg.git>
- 说明：泳听通过命令行调用 ffmpeg，不修改其源码。

### Qt / PySide6

- 组件：PySide6、Shiboken6、Qt 6 运行库（打包在 `_internal/`）
- 来源：<https://pypi.org/project/PySide6/>
- 版本：6.12
- 许可证：**LGPL-3.0**（Qt 6 与 PySide6 的开源许可）
- 源码：<https://code.qt.io/cgit/pyside/pyside-setup.git/>、<https://code.qt.io/cgit/qt/>
- 说明：以动态链接方式使用；如需替换 Qt 库，可自行替换 `_internal/` 下的 Qt DLL。

### Python

- 组件：Python 3.12 运行时（打包在 `_internal/`）
- 来源：<https://www.python.org/>
- 许可证：**PSF-2.0**
- 说明：PyInstaller 将解释器与标准库一并打包。

### PyInstaller

- 组件：打包引导程序（bootloader）
- 来源：<https://pyinstaller.org/>
- 许可证：**GPL-2.0-or-later，附 bootloader 例外条款**
- 说明：例外条款允许打包后的商业/其他许可程序分发。

## 仅构建时使用，不随包分发

### Pillow

- 用途：生成图标与宣传图
- 许可证：MIT-CMU
- 来源：<https://python-pillow.org/>

## 合规说明

- 本项目的完整源码随仓库提供：<https://github.com/twxpda/yongting>
- FFmpeg、Qt/PySide6 的源码可从上述上游地址获取。
- 如果你再分发本软件，请保留本文件与 `LICENSE`，并遵守 GPL-3.0-or-later 的源码提供义务。
