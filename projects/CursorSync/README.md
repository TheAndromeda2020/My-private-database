# Cursor Sync 2.0

两台 Windows 电脑之间同步 Cursor 工程、配置和对话。云端使用同一个 GitHub 私有仓库。

## 使用

1. 两台电脑都登录 GitHub，并准备同一个私有仓库。
2. 打开 `dist\CursorSync.exe`。
3. 点击“设置云端仓库”，填入该私有仓库地址。
4. 在第一台电脑扫描或添加工程，然后点击“同步全部”。
5. 在第二台电脑同样设置这个仓库，再点击“同步全部”。不需要自己执行 Git 命令。

同步对话前请完全退出 Cursor。Cursor 仍在运行时，工程和配置仍会同步，对话会跳过。

MCP 配置只迁移服务器名称、命令和地址，不迁移密钥。API Key、Token、私钥默认不会上传。

开发运行：

```bat
scripts\run_gui.bat
scripts\run_tests.bat
```
