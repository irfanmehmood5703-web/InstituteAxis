package com.schoolflow.clients;

import android.os.Bundle;
import com.schoolflow.mobile.AttendanceUi;
import com.journeyapps.barcodescanner.CaptureActivity;

public final class QrCaptureActivity extends CaptureActivity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        new AttendanceUi(this).colorSystemBars();
    }
}
