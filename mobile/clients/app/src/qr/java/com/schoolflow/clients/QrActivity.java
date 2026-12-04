package com.schoolflow.clients;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.Intent;
import android.graphics.Color;
import android.view.Gravity;
import com.schoolflow.mobile.AttendanceUi;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import com.schoolflow.mobile.PullToRefresh;
import com.schoolflow.mobile.OpeningScreen;
import com.schoolflow.mobile.PasswordVisibility;
import com.google.zxing.integration.android.IntentIntegrator;
import com.google.zxing.integration.android.IntentResult;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

public final class QrActivity extends Activity {
    private static final int UNLOCK = 84;
    private static final String QR = "schoolflow:(student|employee):[a-f0-9]{64}";
    private static final String KEY = "[A-Za-z0-9_-]{40,60}";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final AppUpdates updates = new AppUpdates(this);
    private OpeningScreen opening;
    private JSONObject data;
    private Vault vault;
    private AttendanceUi ui;
    private TextView status, statusTitle, gateLabel;
    private LinearLayout statusCard;
    private AttendanceUi.Direction direction;
    private Button scan, retry, connect;
    private boolean busy;
    private String scanningDirection;
    private QrVoiceFeedback feedback;
    private boolean foreground,opened;
    private record Announcement(String name, boolean alreadyMarked) {}
    private Announcement pendingAnnouncement;
    private Announcement savedScanAnnouncement;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        ui = new AttendanceUi(this);
        ui.colorSystemBars();
        if (saved != null) scanningDirection = saved.getString("direction");
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(AttendanceUi.CANVAS);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        LinearLayout page = ui.column();
        scroll.addView(page);
        page.addView(ui.header("QR Attendance",
                BuildConfig.INSTITUTE_CODE.isEmpty() ? "InstituteAxis" : "InstituteAxis · " + BuildConfig.INSTITUTE_CODE));

        LinearLayout content = ui.column();
        content.setPadding(dp(16), dp(16), dp(16), dp(22));
        page.addView(content);
        LinearLayout scanner = ui.card();
        LinearLayout scanHeading = new LinearLayout(this);
        scanHeading.setGravity(Gravity.CENTER_VERTICAL);
        View target = ui.scanTarget(AttendanceUi.GREEN);
        target.setBackground(ui.shape(0xffe5f2ec, 10, 0));
        scanHeading.addView(target, new LinearLayout.LayoutParams(dp(42), dp(42)));
        LinearLayout labels = ui.column();
        labels.addView(ui.heading("Scan a school card", 18));
        gateLabel = ui.text("", 12, AttendanceUi.MUTED, false);
        ui.add(labels, gateLabel, 1);
        LinearLayout.LayoutParams scanLabels = new LinearLayout.LayoutParams(0, -2, 1);
        scanLabels.setMarginStart(dp(9));
        scanHeading.addView(labels, scanLabels);
        scanner.addView(scanHeading);
        ui.add(scanner, ui.text("Choose the attendance direction", 13, AttendanceUi.INK, true), 12);
        direction = ui.new Direction();
        if (saved != null) direction.setSelection(saved.getString("selected_direction", "in"));
        ui.add(scanner, direction, 5);
        scan = ui.action("Scan QR card", true, this::openScanner);
        ui.add(scanner, scan, 8);
        direction.setOnCheckedChangeListener((group, id) -> updateScanLabel());
        updateScanLabel();
        ui.add(scanner, ui.text("Use a student or staff QR card and wait for the result.", 12, AttendanceUi.MUTED, false), 7);
        ui.add(content, scanner, 0);

        statusCard = ui.card();
        statusTitle = ui.heading("Attendance status", 16);
        status = ui.text("", 13, AttendanceUi.MUTED, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        statusCard.addView(statusTitle);
        ui.add(statusCard, status, 4);
        retry = ui.action("Retry pending scan", true, () -> run(this::deliver));
        ui.add(statusCard, retry, 8);
        ui.add(content, statusCard, 10);

        LinearLayout tools = ui.card();
        tools.addView(ui.heading("Gate tools", 16));
        connect = ui.action("Connection settings", false, this::unlock);
        ui.add(tools, connect, 7);
        ui.add(tools, ui.action("Test voice and sound", false,
                () -> feedback.confirm("", true, false)), 6);
        ui.add(content, tools, 10);
        setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC);
        opening = new OpeningScreen(this, new PullToRefresh(scroll,
                () -> foreground && scan.isEnabled(),
                () -> run(() -> {
                    JSONObject gate = heartbeat(data);
                    if (!gate.getString("scope_id").equals(data.optString("scope"))) {
                        return "Gate identity changed. Verify the connection settings.";
                    }
                    return "Gate connected · #" + data.optInt("device");
                })));
        feedback = new QrVoiceFeedback(this);
        vault = new Vault(this);
        try {
            data = new JSONObject(vault.read());
            show(data.has("pending") ? "Retry the saved scan to confirm attendance."
                    : data.has("device") ? "Latest result will appear after a scan." : "Open Connection settings to register this phone.");
        } catch (Exception error) {
            show("Protected gate storage could not be opened.");
        }
        buttons();
        opening.awaitReady(EndpointPolicy.BASE, () -> { opening.dismiss(); openingComplete(); }, this::openingComplete);
    }

    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        if (pendingAnnouncement != null) {
            announce(pendingAnnouncement);
            pendingAnnouncement = null;
        }
        if (opened) updates.resume();
    }

    private void openingComplete() { opened = true; if (foreground) updates.resume(); }

    @Override protected void onPause() {
        foreground = false;
        if (feedback != null) feedback.stop();
        updates.pause();
        super.onPause();
    }

    private int dp(int value) { return ui.dp(value); }

    private void show(String message) {
        ui.status(statusTitle, status, statusCard, message, data != null && data.has("pending"));
    }

    private void updateScanLabel() {
        scan.setText("out".equals(direction.value()) ? "Scan OUT QR" : "Scan IN QR");
    }

    private void buttons() {
        boolean idle = data != null && !busy && scanningDirection == null;
        boolean configured = data != null && data.has("device");
        boolean pending = data != null && data.has("pending");
        gateLabel.setText(configured ? "Saved gate #" + data.optString("device") : "No gate configured");
        scan.setEnabled(idle && configured && !pending);
        retry.setVisibility(pending ? View.VISIBLE : View.GONE);
        retry.setEnabled(idle && pending);
        direction.setEnabled(idle && configured && !pending);
        connect.setEnabled(idle);
    }

    private void openScanner() {
        if (!scan.isEnabled()) return;
        scanningDirection = direction.value();
        buttons();
        String prompt = ("out".equals(scanningDirection) ? "OUT · " : "IN · ") + getString(R.string.qr_scan_prompt);
        new IntentIntegrator(this).setCaptureActivity(QrCaptureActivity.class)
                .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE).setOrientationLocked(true).setBeepEnabled(false)
                .setPrompt(prompt).initiateScan();
    }

    private void unlock() {
        KeyguardManager keyguard = getSystemService(KeyguardManager.class);
        if (keyguard == null || !keyguard.isDeviceSecure()) {
            show("Set a screen lock before changing the gate connection.");
            return;
        }
        Intent unlock = keyguard.createConfirmDeviceCredentialIntent(getString(R.string.app_name), "Unlock to change gate settings.");
        if (unlock != null) startActivityForResult(unlock, UNLOCK);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putString("direction", scanningDirection);
        state.putString("selected_direction", direction.value());
    }

    @Override protected void onActivityResult(int request, int result, Intent intent) {
        super.onActivityResult(request, result, intent);
        if (request == UNLOCK) {
            if (result == RESULT_OK && data != null && !busy) connectionDialog();
            return;
        }
        IntentResult scanResult = IntentIntegrator.parseActivityResult(request, result, intent);
        if (scanResult == null) return;
        String mark = scanningDirection;
        scanningDirection = null;
        buttons();
        String token = scanResult.getContents();
        if (token == null || mark == null || data == null) return;
        if (!token.matches(QR)) { show("Not marked: Use an InstituteAxis student or staff QR card."); return; }
        run(() -> {
            JSONObject event = new JSONObject().put("event_id", UUID.randomUUID().toString())
                    .put("qr_token", token).put("direction", mark).put("occurred_at", Instant.now().toString());
            store(new JSONObject(data.toString()).put("pending", event));
            return deliver();
        });
    }

    private void connectionDialog() {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(20), 0, dp(20), 0);
        EditText device = field(form, "Gate ID", InputType.TYPE_CLASS_NUMBER);
        if (data.has("device")) device.setText(data.optString("device"));
        EditText key = field(form, "Connection key", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("Connect " + BuildConfig.INSTITUTE_CODE)
                .setView(form).setNegativeButton("Cancel", null).setPositiveButton("Connect", null).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            String id = device.getText().toString().trim();
            String token = key.getText().toString().trim();
            if (!id.matches("[1-9][0-9]{0,8}") || !token.matches(KEY)) {
                key.setError("Enter the registered Gate ID and connection key.");
                return;
            }
            boolean sameGate = id.equals(data.optString("device"));
            if (data.has("pending") && !sameGate) {
                key.setError("Resolve the pending scan before changing gates.");
                return;
            }
            dialog.dismiss();
            run(() -> {
                JSONObject replacement = new JSONObject(data.toString()).put("device", id).put("key", token);
                if (!sameGate) replacement.remove("scope");
                JSONObject checked = heartbeat(replacement);
                if (replacement.has("pending") && !checked.getString("scope_id").equals(replacement.optString("scope"))) {
                    return "The gate identity has changed. Check recent scans before reconnecting.";
                }
                store(replacement.put("scope", checked.getString("scope_id")));
                return "Gate connected · #" + id;
            });
        });
    }

    private EditText field(LinearLayout form, String hint, int type) {
        EditText field = new EditText(this);
        field.setHint(hint);
        field.setInputType(type);
        field.setSaveEnabled(false);
        field.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        PasswordVisibility.addField(form, field, Color.rgb(20,92,70));
        return field;
    }

    private String deliver() throws Exception {
        JSONObject event = data.getJSONObject("pending");
        JSONObject gate = heartbeat(data);
        if (!gate.getString("scope_id").equals(data.optString("scope"))) return "Gate identity changed. Pending scan retained.";
        String marks = gate.getString("marks");
        if (!"both".equals(marks) && !event.getString("direction").equals(marks)) {
            JSONObject state = new JSONObject(data.toString());
            state.remove("pending");
            store(state);
            return "This gate does not allow that direction. Choose IN or OUT and scan again.";
        }
        long age = java.time.Duration.between(Instant.parse(event.getString("occurred_at")), Instant.now()).getSeconds();
        if (age < -60 || age > 840) {
            JSONObject state = new JSONObject(data.toString());
            state.remove("pending");
            store(state);
            return "Scan expired. Check scan history before taking attendance again.";
        }
        Reply reply = post(data, "events", event);
        if (reply.code == 200 || reply.code == 201 || reply.code == 409 || reply.code == 422) {
            JSONObject state = new JSONObject(data.toString());
            state.remove("pending");
            store(state);
            if (reply.code == 200 || reply.code == 201) {
                String outcome = reply.body.getString("outcome");
                if (QrVoicePolicy.shouldAnnounce(outcome)) {
                    savedScanAnnouncement = new Announcement(reply.body.optString("person_name", ""),
                            "Already marked".equals(outcome));
                }
                return outcome + ": " + reply.body.optString("reason");
            }
            return "Scan refused (" + reply.code + "). Check attendance history.";
        }
        return "Scan not confirmed. Retry uses the same submission.";
    }

    private JSONObject heartbeat(JSONObject connection) throws Exception {
        Reply reply = post(connection, "heartbeat", new JSONObject().put("model", android.os.Build.MODEL)
                .put("client_version", BuildConfig.VERSION_NAME));
        if (reply.code != 200 || !reply.body.optString("scope_id").matches("[a-f0-9]{64}")) {
            throw new IllegalStateException("Gate verification failed. Check the ID, key and network.");
        }
        String state = reply.body.getString("status");
        if (!"Approved".equals(state) && !"Pending".equals(state)) throw new IllegalStateException("This gate is paused.");
        Instant server = OffsetDateTime.parse(reply.body.getString("server_time")).toInstant();
        if (Math.abs(java.time.Duration.between(Instant.now(), server).getSeconds()) > 60) {
            throw new IllegalStateException("Set automatic date and time on this phone, then retry.");
        }
        return reply.body;
    }

    private record Reply(int code, JSONObject body) {}

    private Reply post(JSONObject config, String path, JSONObject body) throws Exception {
        String id = config.getString("device"), token = config.getString("key");
        if (!id.matches("[1-9][0-9]{0,8}") || !token.matches(KEY) || BuildConfig.INSTITUTE_CODE.isEmpty()) {
            throw new IllegalStateException("Get the QR Attendance APK from your school’s App Links.");
        }
        HttpsURLConnection connection = (HttpsURLConnection) new URL(EndpointPolicy.BASE
                + "/api/attendance/devices/" + id + "/" + path).openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(10_000);
        connection.setReadTimeout(10_000);
        connection.setRequestMethod("POST");
        connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", "application/json");
        connection.setRequestProperty("Authorization", "Bearer " + token);
        connection.setRequestProperty("X-Institute-Code", BuildConfig.INSTITUTE_CODE);
        if ("events".equals(path)) connection.setRequestProperty("X-Device-Scope", config.getString("scope"));
        try {
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream output = connection.getOutputStream()) { output.write(bytes); }
            int code = connection.getResponseCode();
            if (code >= 300) return new Reply(code, new JSONObject());
            try (InputStream input = connection.getInputStream()) {
                ByteArrayOutputStream buffer = new ByteArrayOutputStream();
                byte[] block = new byte[1024];
                for (int count; (count = input.read(block)) != -1;) {
                    if (buffer.size() + count > 16_384) throw new IllegalStateException("Gate reply too large.");
                    buffer.write(block, 0, count);
                }
                return new Reply(code, new JSONObject(buffer.toString(StandardCharsets.UTF_8.name())));
            }
        } finally { connection.disconnect(); }
    }

    private void store(JSONObject next) throws Exception {
        vault.save(next.toString());
        data = next;
    }

    private void announce(Announcement announcement) {
        feedback.confirm(announcement.name(), false, announcement.alreadyMarked());
    }

    private interface Work { String execute() throws Exception; }

    private void run(Work work) {
        if (busy) return;
        busy = true;
        show("Checking with the school gate…");
        buttons();
        worker.execute(() -> {
            String message;
            savedScanAnnouncement = null;
            try { message = work.execute(); }
            catch (IllegalStateException error) { message = error.getMessage(); }
            catch (Exception error) { message = "Could not confirm the request. Check the connection and retry any pending scan."; }
            String result = message;
            Announcement confirmed = savedScanAnnouncement;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                busy = false;
                show(result);
                if (confirmed != null && !confirmed.name().isEmpty()) {
                    status.setText(confirmed.name() + "\n" + status.getText());
                    status.setVisibility(View.VISIBLE);
                }
                buttons();
                // The scanner activity can return a result before onResume.
                // Retain one confirmed announcement until the activity is visible.
                if (confirmed != null && feedback != null) {
                    if (foreground) announce(confirmed);
                    else pendingAnnouncement = confirmed;
                }
            });
        });
    }

    @Override protected void onDestroy() {
        opening.close();
        worker.shutdown();
        if (feedback != null) feedback.close();
        super.onDestroy();
    }
}
