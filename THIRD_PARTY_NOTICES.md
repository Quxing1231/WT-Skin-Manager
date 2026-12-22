# 第三方组件和数据

涂装管家自己的代码按 [GPL-3.0](LICENSE) 发布。下面这些不是本项目写的，各自按原来的许可使用。

## 组件

| 组件 | 用途与出处 | 许可位置 |
| --- | --- | --- |
| Microsoft DirectXTex · texconv | [dec2026 发行版](https://github.com/microsoft/DirectXTex/releases/tag/dec2026) 的贴图转换工具，即 `程序/bin/texconv.exe` | [MIT](licenses/DirectXTex-MIT.txt) |
| lztans 0.1.1 | [lztans](https://github.com/patodois/lztans)，解压游戏资源用，编译在 `程序/预览/bin/untans.dll` 里。外面包的那一层源码在 `程序/预览/bin/源码` | [MIT](licenses/lztans-MIT.txt)，上游也可选 Apache-2.0 |
| NumPy 2.5.5 | [NumPy](https://numpy.org/)，矩阵和图像运算 | 便携包内 `程序/runtime/site/numpy-2.5.5.dist-info/licenses/`。源码仓库不附带，由 pip 安装 |
| python-zstandard 0.26.0 | [Python 绑定](https://github.com/indygreg/python-zstandard/releases/tag/0.26.0) | 便携包内 `程序/预览/lib/zstandard-0.26.0.dist-info/licenses/LICENSE`。源码仓库不附带，由 pip 安装 |
| Zstandard 1.6.0 | [zstd](https://github.com/facebook/zstd/tree/v1.6.0) 压缩库，随 python-zstandard 一起 | [BSD](licenses/zstd-BSD.txt) |
| Python 3.13 x64 | [CPython](https://www.python.org/)，只在便携包里 | 便携包内 `程序/runtime/LICENSE.txt` |

7-Zip 是可选的外部程序，没有随包附带。

## 参考资料

读取游戏资源的代码参考了 patodois 的 [wt-formats](https://github.com/patodois/wt-formats) 和 [wt-unpack](https://github.com/patodois/wt-unpack)（MIT 或 Apache-2.0），以及 Gaijin 公开的 [DagorEngine](https://github.com/GaijinEntertainment/DagorEngine)。

## 游戏数据

`程序/车名.json` 里的载具代号和中文名来自《战争雷霆》的游戏数据，**不在本项目的 GPL-3.0 许可范围内**。游戏及相关名称、商标、素材归 Gaijin 和各自的权利人所有。本项目不附带游戏模型、贴图或玩家涂装。

## 随仓库附带的程序文件 SHA-256

```text
0b45ededa2cd2ef99e90bdbbc4c201ed96e1cf6497ce188c8a6aedca91f7fa3c  程序/bin/texconv.exe
26245484be5261c3eaaf3522c2a1bfc8e42a0453163dba39974bbcfe591754da  程序/预览/bin/untans.dll
```
