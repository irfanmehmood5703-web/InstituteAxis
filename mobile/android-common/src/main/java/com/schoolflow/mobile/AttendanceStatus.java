package com.schoolflow.mobile;

/** Display mapping only. Server confirmation remains the authority for marks. */
enum AttendanceStatus {
    READY("Attendance status"), CONNECTED("Gate verified"), WORKING("Checking with school"),
    MARKED("Attendance saved"), ALREADY_MARKED("Already marked"),
    NOT_MARKED("Attendance not marked"), PENDING("Pending scan");

    final String title;
    AttendanceStatus(String title) { this.title = title; }

    String detail(String message) {
        if (this == MARKED || this == ALREADY_MARKED || this == NOT_MARKED) {
            int colon = message.indexOf(':');
            if (colon >= 0 && !message.startsWith("Scan refused") && !message.startsWith("Submission refused")) {
                return message.substring(colon + 1).trim();
            }
        }
        return message.trim();
    }

    static AttendanceStatus classify(String message, boolean pending) {
        if (message.startsWith("Marked:")) return MARKED;
        if (message.startsWith("Already marked:")) return ALREADY_MARKED;
        if (message.startsWith("Not marked:") || message.startsWith("Scan refused")
                || message.startsWith("Submission refused")) return NOT_MARKED;
        if (message.startsWith("Submitting") || message.startsWith("Checking")) return WORKING;
        if (pending) return PENDING;
        if (message.startsWith("Gate connected ·")) return CONNECTED;
        return READY;
    }
}
