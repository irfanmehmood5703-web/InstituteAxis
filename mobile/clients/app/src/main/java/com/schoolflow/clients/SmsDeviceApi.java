package com.schoolflow.clients;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

final class SmsDeviceApi {
    static final class Refused extends IOException {
        final int statusCode;
        Refused(int code) {
            super("School SMS request refused");
            statusCode = code;
        }
    }

    static JSONObject call(JSONObject config, String action, JSONObject body) throws Exception {
        if (!SchoolBinding.matches(BuildConfig.INSTITUTE_CODE, BuildConfig.SCHOOL_SCOPE,
                config.optString("code"), config.optString("school_scope", BuildConfig.SCHOOL_SCOPE))) {
            throw new SecurityException("Connection belongs to another school");
        }
        String device = config.getString("device");
        if (!device.matches("[1-9][0-9]{0,8}")) throw new SecurityException("Invalid device");
        HttpURLConnection connection = (HttpURLConnection) new URL(
                EndpointPolicy.BASE + "/api/sms/devices/" + device + "/" + action).openConnection();
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(20000);
            connection.setReadTimeout(20000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setRequestProperty("X-Institute-Code", config.getString("code"));
            connection.setRequestProperty("Authorization", "Bearer " + config.getString("key"));
            if (config.has("scope")) connection.setRequestProperty("X-Device-Scope", config.getString("scope"));
            try (OutputStream out = connection.getOutputStream()) {
                out.write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
            int status = connection.getResponseCode();
            if (status != 200) throw new Refused(status);
            try (InputStream in = connection.getInputStream()) {
                ByteArrayOutputStream data = new ByteArrayOutputStream();
                byte[] buffer = new byte[2048];
                int count;
                while ((count = in.read(buffer)) != -1) {
                    if (data.size() + count > 524288) throw new IOException("SMS response too large");
                    data.write(buffer, 0, count);
                }
                return new JSONObject(data.toString("UTF-8"));
            }
        } finally {
            connection.disconnect();
        }
    }
}
