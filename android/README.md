# CreativeForge Android WebView

This is an independent Android shell for CreativeForge. It loads the
existing React application from a configurable backend URL and does not bundle
backend code, model weights, or cloud model credentials.

## Build

The repository build uses project-local Gradle 8.13 and SDK files under
`android/.toolchain/`. Keep these files out of Git. The same locations are used
for Gradle and Android user caches so the build does not write downloads to the
system drive.

From the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File android\build.ps1 -Variant debug
```

The debug APK is written to `android/app/build/outputs/apk/debug/`.

The release variant can be built with `-Variant release`. It is a debug-signing
release build for development acceptance; production distribution still needs
the team's signing key.

### Icon-only resource rebuild

`rebuild-icon.py` can rebuild the current icon using local `aapt2`, `zipalign`,
`apksigner` and a Java runtime under `.toolchain/`, preserving the original APK's
DEX files and resource IDs. It does not rebuild changed Java code and does not
install or uninstall apps. The base APK is `.toolchain/installed-base.apk`; output
is `artifacts/CreativeForge-Studio-new-icon.apk`.

The local debug signing key and certificate are `.toolchain/icon-debug.pk8` and
`.toolchain/icon-debug.x509.pem`. Keep these private and retain them for future
updates. Original APKs, app-data backups and all signing material stay under the
Git-ignored `.toolchain/` directory; never attach them to public review artifacts.

## Runtime

1. Install the APK on the tablet.
2. Enter the computer's LAN URL, for example `http://192.168.50.10:8600`.
3. Press **测试连接**, then **保存并打开**.
4. The optional token is stored only in Android private preferences and is sent
   to the configured backend as the existing `studio_token` cookie.

The app allows cleartext HTTP only for this local-network WebView use case.
Do not put API keys or model credentials in the app or in the frontend bundle.

## 平板适配（H8—H16）

- 保留现有网页横竖屏布局，只修复导航文字压缩和原生系统栏/键盘避让。
- 资产检查中的原画可点开细节查看，支持 100%—300% 放大、滚动、复位和关闭。
- 试玩触控在失去指针捕获、切后台或窗口失焦时释放按键，避免角色持续移动。
- 网页主文档加载失败后保留错误页，不因加载完成回调而隐藏重试入口。
- 本轮没有新增下载依赖。Android 构建可使用现有项目缓存追加 `--offline`，前端测试使用已有 node_modules。

源码与配置的 ESLint 检查不应把 Vite 遗留临时文件当成源文件；已有临时文件不要为通过检查而擅自删除。
