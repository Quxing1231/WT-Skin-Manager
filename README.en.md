# WT Skin Manager · 战雷涂装管家

[中文](README.md) | **English**

A small Windows tool for managing *War Thunder* user skins. Find skins by vehicle, preview them on the 3D model before installing, place your own images on the model, and compress skins to save disk space.

This is an unofficial, player-made tool, developed with help from Claude. It is currently in beta.

> **The app's interface is in Chinese only for now.** The [button guide](#button-guide) below covers the main functions. You can also try opening the address shown in the black console window in your usual browser and using its page translation. We have not tested that yet.

## Features

- **Compress skins.** Uses Windows' built-in file compression. No skin is deleted, image quality does not change, and you can undo it at any time. On the author's PC, 21.0 GB of skins went down to 5.0 GB. Savings differ from skin to skin.
- **Find and switch skins.** Lists installed skins together with the ones in your Desktop and Downloads folders. Install, switch, put away and restore them.
- **3D preview.** See a skin on the vehicle without starting the game. For aircraft, you can also look around from the cockpit.
- **Edit on the model.** Drag an image onto the vehicle, resize and rotate it, change the base colour or finish, then save the result as a new skin.
- **Compare versions.** Highlights what changed between two versions of a skin.

## Download and start

> **Get the app from [Releases](https://github.com/Quxing1231/WT-Skin-Manager/releases) and pick the file ending in `-win-x64.zip`.** Do not use the green **Code → Download ZIP** button. That is the source code (the folder name ends in `-main`) and it will not start without Python installed.

1. Open **Releases** in this repository, expand **Assets** and download the file ending in `-win-x64.zip`. `Source code` is only the source. If there is no Windows file yet, please wait for the test build.
2. Back up the `UserSkins` folder in your game directory first.
3. Before extracting, right-click the ZIP and choose **Properties**. If there is an **Unblock** box at the bottom, tick it and click **OK**. This usually avoids the "publisher could not be verified" warning. Only do this for files from this repository's Releases page.
4. Extract the whole ZIP into a new folder. Do not delete the `程序` folder inside it.
5. Double-click `涂装管家.cmd`. Python is included, so there is nothing else to install.
6. Keep the black console window open while you use the app, and close it when you are done.

Windows may show a "Windows protected your PC" message. Check that you downloaded the file from this repository's Releases page, then choose **More info → Run anyway**. Do not run copies from other sources.

## Button guide

| Button | Meaning |
| --- | --- |
| Search box at the top | Search by vehicle name, code or folder name, such as `su35` |
| 刷新 | Refresh the list |
| 装上 | Install |
| 换上这版 | Install this version and put the old one away |
| 两版都留 | Install this version and keep the old one |
| 装到车上看 | Preview on the vehicle |
| 坐进座舱 | Sit in the cockpit (aircraft) |
| 存展示图 | Save a showcase image with several angles |
| 查接缝 | Check whether the artwork lines up across texture seams |
| 改图 / 接着改 | Edit / continue editing |
| 放一张图 | Add an image |
| 调整框 | Adjust the area an image fills |
| 整车底色 | Base colour for the whole vehicle |
| 存成涂装 | Save as a skin |
| 收起来 / 放回去 | Put away (the game stops loading it) / restore |
| 压小 / 还原 | Compress / undo compression |
| 打包发人 | Pack into a ZIP to share. Ask the author first if the skin is not yours |

After installing or saving a skin, go back to the game, open that vehicle's customization screen, refresh the user skin list and select the skin.

## Requirements and your data

- Windows 10 or 11, 64-bit. ZIP archives work directly. For 7z and RAR, install 7-Zip or extract them yourself.
- The 3D preview needs the game installed on the same PC and a browser with WebGL 2. Some vehicles cannot be previewed, and lighting and materials are approximate.
- The app runs locally and does not upload anything. It reads the game folder and looks for skins in places such as Desktop and Downloads. Installing, switching, putting away and exporting skins will write or move files.
- To upgrade, extract the new version into a new folder, then copy over `我的工程` (your projects), `存的图` (saved images) and `数据` (data) from the old one.

## Run from source

You need Windows x64 and Python 3.13. In the repository folder, run:

```powershell
py -m pip install -r requirements.txt
```

Then double-click `涂装管家.cmd`.

## Feedback

Open an issue. **English is welcome.** Please include the app version, game version, vehicle and the last steps you took. Do not post the full `日志.txt` log. Paste only the relevant lines and remove personal information first.

## Disclaimer

This tool is not affiliated with, endorsed by or sponsored by Gaijin Entertainment. It is provided as is, without warranty of any kind. Back up your skins before using it. You are responsible for following the game's terms and for any loss resulting from its use. Only use images you have the right to use, and ask the author before sharing or modifying someone else's skin. Game names, trademarks and assets belong to their respective owners.

## License

Copyright (C) 2026 曲星

The project's own code is released under the [GNU GPL v3](LICENSE) (GPL-3.0-only). Third-party components and game data are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) (in Chinese).
