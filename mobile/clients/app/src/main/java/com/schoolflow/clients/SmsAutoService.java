package com.schoolflow.clients;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.IBinder;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.telephony.ServiceState;
import android.telephony.SmsManager;
import android.telephony.TelephonyManager;
import android.telephony.SubscriptionManager;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** Owns the school SIM sender while enabled, including when the activity is closed. */
public final class SmsAutoService extends Service {
    private static final String CHANNEL = "school_sms_sending";
    private static final String STOP = "com.schoolflow.clients.STOP_AUTO_SMS";
    private static final int NOTICE = 7314;
    private static final int OUTBOX_CHECK_SECONDS = 5;
    private static final int RETRY_SECONDS = 15;
    private static final long WAKE_RENEWAL_MS = TimeUnit.MINUTES.toMillis(10);
    private static boolean running;
    private static boolean stopping;
    private static String status = "";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private volatile boolean stopRequested, destroyed;
    private PowerManager.WakeLock wake;
    private final Runnable renewWake=this::keepCpuAvailable;
    private Vault vault;
    private JSONObject config;
    private int sim;
    private boolean authorized;

    static boolean running() { return running; }
    static boolean stopping() { return stopping; }
    static String status() { return status; }

    static void enable(Activity activity) {
        if (running) return;
        running = true;
        status = "Starting automatic sending…";
        try {
            activity.startForegroundService(new Intent(activity, SmsAutoService.class));
        } catch (RuntimeException error) {
            running = false;
            status = "Android could not start auto-send. Open the app and try again.";
        }
    }

    static void disable(Context context) {
        if (running) context.startService(new Intent(context, SmsAutoService.class).setAction(STOP));
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (intent == null || !"sms".equals(BuildConfig.ROLE)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (STOP.equals(intent.getAction())) {
            if (vault == null) {
                stopSelf();
            } else {
                stopRequested = true;
                stopping = true;
                show("Stopping after the current message check.");
                worker.execute(this::finishIfIdle);
            }
            return START_NOT_STICKY;
        }
        if (vault != null) return START_NOT_STICKY;
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(CHANNEL, "SMS automatic sending",
                NotificationManager.IMPORTANCE_LOW));
        startForeground(NOTICE, notification("Checking for school messages"));
        vault = new Vault(this);
        wake = getSystemService(PowerManager.class)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, getPackageName() + ":auto_sms");
        wake.setReferenceCounted(false);
        keepCpuAvailable();
        worker.execute(this::load);
        return START_NOT_STICKY;
    }

    private void keepCpuAvailable() {
        // Keep polling with the screen off, with each wake lock acquisition time-bounded.
        wake.acquire(WAKE_RENEWAL_MS + TimeUnit.MINUTES.toMillis(2));
        main.postDelayed(renewWake, WAKE_RENEWAL_MS);
    }

    private void finishIfIdle() {
        if (stopRequested && !destroyed) finish("Auto-send is off.");
    }

    private void load() {
        try {
            config = new JSONObject(vault.read());
            sim = config.optInt("sim", -1);
            if (!config.has("scope") || config.has("batch") || config.has("job")) {
                finish("Open manual tools and review the previous send before enabling auto-send.");
                return;
            }
            check();
        } catch (Exception error) {
            finish("Saved school connection could not be opened.");
        }
    }

    private void check() {
        if (destroyed) return;
        if (stopRequested) { finishIfIdle(); return; }
        try {
            if (config.has("job") && config.has("outcome")) {
                report();
                return;
            }
            if (!simAvailable()) {
                finish("Auto-send stopped. Check the selected SIM and permissions.");
                return;
            }
            if (waitingForMobileNetwork()) {
                show("Waiting for mobile signal. Auto-send will check again.");
                schedule(RETRY_SECONDS);
                return;
            }
            JSONObject response = SmsDeviceApi.call(config, "claim", new JSONObject().put("automatic", true));
            int wait = response.optInt("wait_seconds");
            if (wait > 0) {
                show("Waiting for the next sending interval.");
                schedule(wait);
                return;
            }
            JSONObject job = response.optJSONObject("job");
            if (job == null) {
                show("Auto-send is on. Waiting for school messages.");
                schedule(OUTBOX_CHECK_SECONDS);
                return;
            }
            if (stopRequested || destroyed) { finishIfIdle(); return; }
            config.put("job", job).put("stage", "started").put("outcome", "unknown");
            save();
            SmsDeviceApi.call(config, "start", reference());
            authorized = true;
            String outcome = stopRequested || destroyed || !simAvailable() ? "unknown" : send(job);
            config.put("outcome", outcome);
            save();
            report();
        } catch (SmsDeviceApi.Refused error) {
            if ((error.statusCode >= 500 || error.statusCode == 429) && canRetry()) waitForConnection();
            else finish("Auto-send paused. Review the school connection or the last message.");
        } catch (IOException error) {
            if (canRetry()) waitForConnection();
            else finish("Auto-send paused. Review the last message before continuing.");
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        } catch (Exception error) {
            finish("Auto-send paused. Open the app to review the last message.");
        }
    }

    private boolean canRetry() {
        return !config.has("job") || authorized;
    }

    private void waitForConnection() {
        show("Waiting for internet. Auto-send will check again.");
        schedule(RETRY_SECONDS);
    }

    private void schedule(int seconds) {
        if (stopRequested) finishIfIdle();
        else if (!destroyed) worker.schedule(this::check, seconds, TimeUnit.SECONDS);
    }

    private JSONObject reference() throws Exception {
        JSONObject job = config.getJSONObject("job");
        return new JSONObject().put("id", job.getString("id")).put("token", job.getString("token"));
    }

    private void save() {
        try {
            vault.save(config.toString());
        } catch (Exception error) {
            throw new IllegalStateException("Could not protect recent SMS state", error);
        }
    }

    private void report() throws Exception {
        String outcome = config.getString("outcome");
        SmsDeviceApi.call(config, "result", reference().put("state", outcome)
                .put("detail", "Android SIM submission; recipient delivery not verified"));
        config.remove("job");
        config.remove("stage");
        config.remove("outcome");
        save();
        authorized = false;
        if (!"sent".equals(outcome)) {
            finish("SMS result uncertain. Review the school outbox before sending more.");
        } else if (stopRequested) {
            finishIfIdle();
        } else {
            show("SMS submitted to the mobile network.");
            schedule(1);
        }
    }

    // Only the SMS flavor registers this service. Check its runtime grants before reading SIM data.
    @SuppressLint("MissingPermission")
    private boolean simAvailable() {
        if (sim < 0 || checkSelfPermission(Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED
                || checkSelfPermission(Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) {
            return false;
        }
        try {
            return getSystemService(SubscriptionManager.class).getActiveSubscriptionInfo(sim) != null;
        } catch (RuntimeException error) {
            return false;
        }
    }

    @SuppressLint("MissingPermission")
    private boolean waitingForMobileNetwork() {
        try {
            ServiceState state = getSystemService(TelephonyManager.class)
                    .createForSubscriptionId(sim).getServiceState();
            return state != null && state.getState() != ServiceState.STATE_IN_SERVICE;
        } catch (RuntimeException unavailable) {
            return false;
        }
    }

    @SuppressLint("MissingPermission")
    private String send(JSONObject job) throws Exception {
        SmsManager manager = SmsManager.getSmsManagerForSubscriptionId(sim);
        ArrayList<String> parts = manager.divideMessage(job.getString("text"));
        if (parts.isEmpty()) return "unknown";
        String action = getPackageName() + ".AUTO_SENT." + UUID.randomUUID();
        CountDownLatch callbacks = new CountDownLatch(parts.size());
        Set<Integer> received = new HashSet<>();
        boolean[] uncertain = {false};
        BroadcastReceiver receiver = new BroadcastReceiver() {
            @Override public void onReceive(Context context, Intent intent) {
                int part = intent.getIntExtra("part", -1);
                if (part < 0 || part >= parts.size() || !received.add(part)) return;
                if (getResultCode() != Activity.RESULT_OK) uncertain[0] = true;
                callbacks.countDown();
            }
        };
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, new IntentFilter(action), RECEIVER_NOT_EXPORTED);
        else registerReceiver(receiver, new IntentFilter(action));
        try {
            ArrayList<PendingIntent> receipts = new ArrayList<>();
            for (int i = 0; i < parts.size(); i++) {
                receipts.add(PendingIntent.getBroadcast(this, i, new Intent(action)
                        .setPackage(getPackageName()).putExtra("part", i), PendingIntent.FLAG_IMMUTABLE));
            }
            if (stopRequested || destroyed) return "unknown";
            show("Submitting SMS to the mobile network.");
            manager.sendMultipartTextMessage(job.getString("phone"), null, parts, receipts, null);
            return callbacks.await(90, TimeUnit.SECONDS) && !uncertain[0] ? "sent" : "unknown";
        } catch (RuntimeException error) {
            return "unknown";
        } finally {
            unregisterReceiver(receiver);
        }
    }

    private Notification notification(String detail) {
        Intent open = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent view = PendingIntent.getActivity(this, NOTICE, open, PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, NOTICE,
                new Intent(this, SmsAutoService.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_dialog_email)
                .setContentTitle("School SMS auto-send").setContentText(detail).setContentIntent(view)
                .setVisibility(Notification.VISIBILITY_PRIVATE).setOnlyAlertOnce(true).setOngoing(true)
                .addAction(new Notification.Action.Builder(null, "Stop sending", stop).build()).build();
    }

    private void show(String detail) {
        main.post(() -> {
            if (destroyed || detail.equals(status)) return;
            status = detail;
            getSystemService(NotificationManager.class).notify(NOTICE, notification(detail));
        });
    }

    private void finish(String detail) {
        main.post(() -> {
            if (destroyed) return;
            status = detail;
            stopSelf();
        });
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onDestroy() {
        destroyed = true;
        worker.shutdownNow();
        main.removeCallbacks(renewWake);
        if (wake != null && wake.isHeld()) wake.release();
        stopForeground(STOP_FOREGROUND_REMOVE);
        running = false;
        stopping = false;
        super.onDestroy();
    }
}
