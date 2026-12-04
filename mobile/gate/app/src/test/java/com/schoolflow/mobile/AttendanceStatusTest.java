package com.schoolflow.mobile;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class AttendanceStatusTest {
    @Test public void onlyConfirmedServerOutcomesUseTheSavedStates() {
        assertEquals(AttendanceStatus.MARKED, AttendanceStatus.classify("Marked: Attendance saved.", false));
        assertEquals(AttendanceStatus.ALREADY_MARKED,
                AttendanceStatus.classify("Already marked: An IN mark is already recorded.", false));
        assertEquals(AttendanceStatus.NOT_MARKED, AttendanceStatus.classify("Not marked: Gate is paused.", false));
        assertEquals(AttendanceStatus.NOT_MARKED, AttendanceStatus.classify("Submission refused (422). Check history.", false));
        assertEquals(AttendanceStatus.READY, AttendanceStatus.classify("A mark could not be saved.", false));
    }

    @Test public void connectionAndPendingStatesAreNotAttendanceSuccess() {
        assertEquals(AttendanceStatus.CONNECTED, AttendanceStatus.classify("Gate connected · #12", false));
        assertEquals(AttendanceStatus.PENDING, AttendanceStatus.classify("Gate connected · #12", true));
        assertEquals(AttendanceStatus.PENDING, AttendanceStatus.classify("Retry the saved scan.", true));
        assertEquals(AttendanceStatus.WORKING, AttendanceStatus.classify("Checking with the school gate…", true));
        assertEquals("An IN mark is required before OUT.", AttendanceStatus.NOT_MARKED.detail(
                "Not marked: An IN mark is required before OUT."));
    }
}
