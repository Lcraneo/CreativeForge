package com.creativeforge.studio;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Base64;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Native shell only: the Studio UI and all business behavior remain in React. */
public final class MainActivity extends Activity {
    private static final String PREFS = "creativeforge_connection";
    private static final String KEY_BACKEND = "backend_url";
    private static final String KEY_TOKEN = "studio_token";
    private static final String DEFAULT_BACKEND = "";
    private static final int FILE_CHOOSER_REQUEST = 4101;

    private final ExecutorService networkExecutor = Executors.newSingleThreadExecutor();
    private SharedPreferences preferences;
    private FrameLayout root;
    private WebView webView;
    private View errorView;
    private EditText backendInput;
    private EditText tokenInput;
    private TextView statusText;
    private ProgressBar progressBar;
    private ValueCallback<Uri[]> filePathCallback;
    private String backendOrigin = "";
    private boolean showingWebView;
    private boolean webStateRestored;
    private boolean mainFrameFailed;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        getWindow().setStatusBarColor(Color.rgb(24, 33, 31));
        getWindow().setNavigationBarColor(Color.rgb(24, 33, 31));
        preferences = getSharedPreferences(PREFS, MODE_PRIVATE);
        buildRoot();
        registerBackCallback();

        if (savedInstanceState != null) {
            webStateRestored = savedInstanceState.getBoolean("web_state_restored", false);
            backendOrigin = savedInstanceState.getString("backend_origin", "");
        }

        if (webStateRestored && webView != null) {
            showingWebView = true;
            webView.restoreState(savedInstanceState);
            showWebView();
        } else {
            showConnectionPage();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        outState.putBoolean("web_state_restored", showingWebView && webView != null);
        outState.putString("backend_origin", backendOrigin);
        if (showingWebView && webView != null) {
            webView.saveState(outState);
        }
        super.onSaveInstanceState(outState);
    }

    @Override
    protected void onDestroy() {
        networkExecutor.shutdownNow();
        if (webView != null) {
            webView.removeJavascriptInterface("CreativeForgeDownloads");
            webView.destroy();
        }
        super.onDestroy();
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void buildRoot() {
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.rgb(244, 243, 238));
        setContentView(root);
        // Android 15+ 的边到边窗口需要原生避让系统栏与键盘，网页无需猜测高度。
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets safe = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                                | WindowInsets.Type.ime());
                view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
                android.view.WindowInsetsController controller = view.getWindowInsetsController();
                if (controller != null) {
                    int appearance = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                            | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                    controller.setSystemBarsAppearance(appearance, appearance);
                }
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        root.requestApplyInsets();

        webView = new WebView(this);
        webView.setVisibility(View.GONE);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setSupportMultipleWindows(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        webView.addJavascriptInterface(new DownloadBridge(), "CreativeForgeDownloads");
        webView.setWebViewClient(new StudioWebViewClient());
        webView.setWebChromeClient(new StudioChromeClient());
        webView.setDownloadListener(new StudioDownloadListener());
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        errorView = buildErrorView();
        errorView.setVisibility(View.GONE);
        root.addView(errorView, new FrameLayout.LayoutParams(-1, -1));
    }

    private View buildErrorView() {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER_HORIZONTAL);
        panel.setPadding(dp(28), dp(28), dp(28), dp(28));

        TextView title = label("无法连接 CreativeForge", 22, Color.rgb(24, 33, 31));
        title.setGravity(Gravity.CENTER);
        panel.addView(title, matchWrap());

        TextView detail = label("请检查电脑后端是否运行、平板是否和电脑在同一局域网。", 15,
                Color.rgb(78, 91, 86));
        detail.setGravity(Gravity.CENTER);
        detail.setPadding(0, dp(12), 0, dp(24));
        panel.addView(detail, matchWrap());

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        actions.setGravity(Gravity.CENTER);
        Button retry = button("重试");
        retry.setOnClickListener(v -> loadBackend());
        Button settings = button("连接设置");
        settings.setOnClickListener(v -> showConnectionPage());
        actions.addView(retry, buttonParams());
        actions.addView(settings, buttonParams());
        panel.addView(actions, matchWrap());
        return panel;
    }

    private void showConnectionPage() {
        showingWebView = false;
        webView.setVisibility(View.GONE);
        errorView.setVisibility(View.GONE);
        removeConnectionPage();

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(28), dp(36), dp(28), dp(28));
        panel.setGravity(Gravity.CENTER_HORIZONTAL);

        TextView eyebrow = label("CREATIVEFORGE / CHALLENGE 2", 12, Color.rgb(68, 97, 76));
        eyebrow.setLetterSpacing(0.12f);
        panel.addView(eyebrow, matchWrap());

        TextView title = label("连接 Studio", 30, Color.rgb(24, 33, 31));
        title.setPadding(0, dp(10), 0, dp(8));
        panel.addView(title, matchWrap());

        TextView intro = label("输入运行 CreativeForge 后端的电脑地址。连接后，APP 会复用现有网页、图片、任务进度和导出能力。", 15,
                Color.rgb(78, 91, 86));
        intro.setPadding(0, 0, 0, dp(24));
        panel.addView(intro, matchWrap());

        panel.addView(label("后端地址", 13, Color.rgb(24, 33, 31)), matchWrap());
        backendInput = input(preferences.getString(KEY_BACKEND, DEFAULT_BACKEND), "例如 http://192.168.50.10:8600");
        backendInput.setSingleLine(true);
        backendInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        panel.addView(backendInput, inputParams());

        panel.addView(label("访问令牌（可选）", 13, Color.rgb(24, 33, 31)), matchWrap());
        tokenInput = input(preferences.getString(KEY_TOKEN, ""), "仅在后端启用 STUDIO_AUTH_TOKEN 时填写");
        tokenInput.setSingleLine(true);
        tokenInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        panel.addView(tokenInput, inputParams());

        statusText = label("未测试连接", 14, Color.rgb(78, 91, 86));
        statusText.setPadding(0, dp(16), 0, dp(8));
        panel.addView(statusText, matchWrap());

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        Button test = button("测试连接");
        test.setOnClickListener(v -> testConnection());
        Button save = button("保存并打开");
        save.setOnClickListener(v -> saveAndOpen());
        actions.addView(test, matchWrap());
        actions.addView(save, matchWrap());
        panel.addView(actions, matchWrap());

        TextView note = label("当前支持局域网 HTTP。请填写电脑的局域网 IPv4 地址，不要填写 127.0.0.1 或 0.0.0.0。云端模型密钥不会写入此 APP。", 13,
                Color.rgb(78, 91, 86));
        note.setPadding(0, dp(26), 0, 0);
        panel.addView(note, matchWrap());
        scroll.addView(panel);
        root.addView(scroll, new FrameLayout.LayoutParams(-1, -1));
    }

    private void testConnection() {
        final String url = normalizeUrl(backendInput.getText().toString());
        if (url == null) {
            statusText.setText("地址格式不正确，请使用 http:// 或 https://");
            return;
        }
        statusText.setText("正在测试连接…");
        final String token = tokenInput.getText().toString().trim();
        networkExecutor.execute(() -> {
            String result;
            try {
                HttpURLConnection connection = (HttpURLConnection) new URL(url + "/api/health").openConnection();
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(8000);
                connection.setRequestProperty("Accept", "application/json");
                if (!token.isEmpty()) connection.setRequestProperty("Authorization", "Bearer " + token);
                int code = connection.getResponseCode();
                result = code >= 200 && code < 300 ? "连接成功：/api/health 返回 " + code : "后端返回 HTTP " + code;
                connection.disconnect();
            } catch (Exception error) {
                result = "连接失败：" + friendlyNetworkError(error);
            }
            final String message = result;
            runOnUiThread(() -> statusText.setText(message));
        });
    }

    private void saveAndOpen() {
        String url = normalizeUrl(backendInput.getText().toString());
        if (url == null) {
            statusText.setText("地址格式不正确，请使用 http:// 或 https://");
            return;
        }
        String token = tokenInput.getText().toString().trim();
        preferences.edit().putString(KEY_BACKEND, url).putString(KEY_TOKEN, token).apply();
        backendOrigin = originOf(url);
        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setCookie(backendOrigin, "studio_token=" + Uri.encode(token) + "; Path=/; SameSite=Strict");
        cookies.flush();
        loadBackend();
    }

    private void loadBackend() {
        String saved = preferences.getString(KEY_BACKEND, "");
        String url = normalizeUrl(saved);
        if (url == null) {
            showConnectionPage();
            return;
        }
        backendOrigin = originOf(url);
        showingWebView = true;
        removeConnectionPage();
        mainFrameFailed = false;
        errorView.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        webView.loadUrl(url);
    }

    private void showWebView() {
        removeConnectionPage();
        webView.setVisibility(View.VISIBLE);
        errorView.setVisibility(View.GONE);
    }

    private void removeConnectionPage() {
        for (int index = root.getChildCount() - 1; index >= 0; index--) {
            View child = root.getChildAt(index);
            if (child != webView && child != errorView) root.removeViewAt(index);
        }
    }

    private void registerBackCallback() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                    new OnBackInvokedCallback() {
                        @Override
                        public void onBackInvoked() {
                            handleBackPressed();
                        }
                    });
        }
    }

    private void handleBackPressed() {
        if (showingWebView && webView != null && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        if (showingWebView) {
            showConnectionPage();
            return;
        }
        super.onBackPressed();
    }

    @SuppressLint("GestureBackNavigation")
    @Override
    public void onBackPressed() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) handleBackPressed();
    }

    private String normalizeUrl(String raw) {
        String value = raw == null ? "" : raw.trim();
        if (value.isEmpty()) return null;
        if (!value.matches("(?i)^https?://.+")) return null;
        try {
            Uri uri = Uri.parse(value);
            if (uri.getHost() == null || uri.getHost().isEmpty()) return null;
            return value.replaceAll("/+$", "");
        } catch (Exception ignored) {
            return null;
        }
    }

    private String originOf(String url) {
        Uri uri = Uri.parse(url);
        return uri.getScheme() + "://" + uri.getAuthority();
    }

    private String friendlyNetworkError(Exception error) {
        if (error.getMessage() == null || error.getMessage().isEmpty()) return error.getClass().getSimpleName();
        return error.getMessage();
    }

    private final class StudioWebViewClient extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri target = request.getUrl();
            if (backendOrigin.isEmpty() || target.toString().startsWith(backendOrigin)) return false;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, target));
            } catch (ActivityNotFoundException ignored) {
                Toast.makeText(MainActivity.this, "无法打开此链接", Toast.LENGTH_SHORT).show();
            }
            return true;
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            super.onPageFinished(view, url);
            // 错误文档也会触发 onPageFinished，不能因此把重试入口隐藏。
            if (!mainFrameFailed) errorView.setVisibility(View.GONE);
            progressBar = null;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            super.onReceivedError(view, request, error);
            if (request.isForMainFrame()) {
                mainFrameFailed = true;
                showWebError();
            }
        }

        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            showWebError();
            return true;
        }
    }

    private final class StudioChromeClient extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView webView, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (filePathCallback != null) filePathCallback.onReceiveValue(null);
            filePathCallback = callback;
            Intent intent;
            try {
                intent = params.createIntent();
            } catch (Exception ignored) {
                intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                intent.setType("*/*");
            }
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(intent, FILE_CHOOSER_REQUEST);
            } catch (ActivityNotFoundException error) {
                filePathCallback.onReceiveValue(null);
                filePathCallback = null;
                Toast.makeText(MainActivity.this, "系统没有可用的文件选择器", Toast.LENGTH_LONG).show();
            }
            return true;
        }
    }

    private final class StudioDownloadListener implements DownloadListener {
        @Override
        public void onDownloadStart(String url, String userAgent, String contentDisposition, String mimeType, long contentLength) {
            if (url.startsWith("blob:")) {
                downloadBlob(url, URLUtil.guessFileName(url, contentDisposition, mimeType), mimeType);
                return;
            }
            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
            request.setTitle(URLUtil.guessFileName(url, contentDisposition, mimeType));
            request.setDescription("CreativeForge 导出文件");
            request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS,
                    URLUtil.guessFileName(url, contentDisposition, mimeType));
            request.setMimeType(mimeType == null ? "application/octet-stream" : mimeType);
            String cookie = CookieManager.getInstance().getCookie(url);
            if (cookie != null) request.addRequestHeader("Cookie", cookie);
            String token = preferences.getString(KEY_TOKEN, "");
            if (!token.isEmpty()) request.addRequestHeader("Authorization", "Bearer " + token);
            DownloadManager manager = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
            if (manager != null) {
                manager.enqueue(request);
                Toast.makeText(MainActivity.this, "已加入下载，文件保存在 Download 文件夹", Toast.LENGTH_LONG).show();
            }
        }
    }

    private final class DownloadBridge {
        @JavascriptInterface
        public void saveBase64(String filename, String mimeType, String encoded) {
            networkExecutor.execute(() -> {
                try {
                    byte[] bytes = Base64.getDecoder().decode(encoded);
                    Uri uri;
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        android.content.ContentValues values = new android.content.ContentValues();
                        values.put(MediaStore.Downloads.DISPLAY_NAME, safeFilename(filename));
                        values.put(MediaStore.Downloads.MIME_TYPE, mimeType == null ? "application/octet-stream" : mimeType);
                        values.put(MediaStore.Downloads.IS_PENDING, 1);
                        uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                        if (uri == null) throw new IOException("无法创建下载文件");
                        try (OutputStream output = getContentResolver().openOutputStream(uri)) {
                            if (output == null) throw new IOException("无法打开下载文件");
                            output.write(bytes);
                        }
                        values.clear();
                        values.put(MediaStore.Downloads.IS_PENDING, 0);
                        getContentResolver().update(uri, values, null, null);
                    } else {
                        File directory = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                        if (!directory.exists() && !directory.mkdirs()) throw new IOException("无法创建 Download 文件夹");
                        File file = new File(directory, safeFilename(filename));
                        try (FileOutputStream output = new FileOutputStream(file)) { output.write(bytes); }
                        uri = Uri.fromFile(file);
                    }
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "文件已保存到 Download", Toast.LENGTH_LONG).show());
                } catch (Exception error) {
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "文件保存失败：" + error.getMessage(), Toast.LENGTH_LONG).show());
                }
            });
        }
    }

    private void downloadBlob(String url, String filename, String mimeType) {
        try {
            String script = "fetch(" + JSONObject.quote(url) + ").then(r=>r.blob()).then(b=>new Promise((ok,no)=>{const f=new FileReader();f.onload=()=>ok(f.result);f.onerror=no;f.readAsDataURL(b)})).then(x=>window.CreativeForgeDownloads.saveBase64(" + JSONObject.quote(safeFilename(filename)) + "," + JSONObject.quote(mimeType == null ? "application/octet-stream" : mimeType) + ",x.split(',')[1])).catch(()=>{});";
            webView.evaluateJavascript(script, null);
        } catch (Exception error) {
            Toast.makeText(this, "无法准备下载文件", Toast.LENGTH_LONG).show();
        }
    }

    private void showWebError() {
        webView.setVisibility(View.GONE);
        errorView.setVisibility(View.VISIBLE);
    }

    private String safeFilename(String filename) {
        String value = filename == null || filename.trim().isEmpty() ? "creativeforge-download" : filename.trim();
        return value.replaceAll("[\\\\/:*?\"<>|]", "_");
    }

    private TextView label(String text, int size, int color) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        return view;
    }

    private EditText input(String value, String hint) {
        EditText view = new EditText(this);
        view.setText(value);
        view.setHint(hint);
        view.setTextSize(16);
        view.setTextColor(Color.rgb(24, 33, 31));
        view.setHintTextColor(Color.rgb(130, 142, 136));
        view.setPadding(dp(14), 0, dp(14), 0);
        return view;
    }

    private Button button(String text) {
        Button button = new Button(this);
        button.setText(text);
        button.setTextSize(15);
        button.setTextColor(Color.WHITE);
        button.setAllCaps(false);
        button.setMinHeight(dp(52));
        button.setBackgroundColor(Color.rgb(68, 97, 76));
        return button;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(-1, -2);
    }

    private LinearLayout.LayoutParams inputParams() {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(54));
        params.setMargins(0, dp(8), 0, dp(18));
        return params;
    }

    private LinearLayout.LayoutParams buttonParams() {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(54));
        params.setMargins(0, dp(6), 0, dp(6));
        return params;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != FILE_CHOOSER_REQUEST || filePathCallback == null) return;
        Uri[] results = null;
        if (resultCode == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                int count = data.getClipData().getItemCount();
                results = new Uri[count];
                for (int index = 0; index < count; index++) results[index] = data.getClipData().getItemAt(index).getUri();
            } else if (data.getData() != null) {
                results = new Uri[]{data.getData()};
            }
        }
        filePathCallback.onReceiveValue(results);
        filePathCallback = null;
    }
}
