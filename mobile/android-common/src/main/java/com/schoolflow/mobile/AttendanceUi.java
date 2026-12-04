package com.schoolflow.mobile;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.TextView;

/** Shared native visual components for the two attendance clients. */
public final class AttendanceUi {
    public static final int CANVAS = 0xfff2f6f4;
    public static final int INK = 0xff172b28;
    public static final int MUTED = 0xff526863;
    public static final int GREEN = 0xff125b46;
    public static final int DEEP = 0xff102c29;
    private static final int LINE = 0xffd8e3df;
    private static final int MINT = 0xffe5f2ec;
    private static final int WHITE = Color.WHITE;

    private final Activity activity;

    public AttendanceUi(Activity activity) { this.activity = activity; }

    public int dp(int value) { return Math.round(value * activity.getResources().getDisplayMetrics().density); }

    public void colorSystemBars() {
        activity.getWindow().setStatusBarColor(DEEP);
        activity.getWindow().setNavigationBarColor(DEEP);
        activity.getWindow().getDecorView().setSystemUiVisibility(0);
    }

    public LinearLayout column() {
        LinearLayout layout = new LinearLayout(activity);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    public TextView text(CharSequence value, int size, int color, boolean bold) {
        TextView view = new TextView(activity);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    public TextView heading(CharSequence value, int size) {
        TextView view = text(value, size, INK, true);
        if (android.os.Build.VERSION.SDK_INT >= 28) view.setAccessibilityHeading(true);
        return view;
    }

    public void add(LinearLayout layout, View child, int top) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(top);
        layout.addView(child, lp);
    }

    public GradientDrawable shape(int fill, int radius, int border) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setCornerRadius(dp(radius));
        if (border != 0) drawable.setStroke(dp(1), border);
        return drawable;
    }

    public LinearLayout card() {
        LinearLayout card = column();
        card.setBackground(shape(WHITE, 16, LINE));
        card.setPadding(dp(14), dp(12), dp(14), dp(12));
        return card;
    }

    public View header(CharSequence title, CharSequence subtitle) {
        LinearLayout row = new LinearLayout(activity);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackground(new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{DEEP, 0xff175344}));
        row.setPadding(dp(16), dp(12), dp(16), dp(12));
        ImageView logo = new ImageView(activity);
        logo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        logo.setImageDrawable(activity.getApplicationInfo().loadIcon(activity.getPackageManager()));
        logo.setBackground(shape(WHITE, 11, 0));
        logo.setClipToOutline(true);
        logo.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.addView(logo, new LinearLayout.LayoutParams(dp(43), dp(43)));
        LinearLayout labels = column();
        TextView main = text(title, 20, WHITE, true);
        labels.addView(main);
        add(labels, text(subtitle, 12, 0xffc2e6da, false), 1);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -2, 1);
        lp.setMarginStart(dp(10));
        row.addView(labels, lp);
        return row;
    }

    private RippleDrawable touch(int fill, int edge) {
        return new RippleDrawable(ColorStateList.valueOf(0x24125b46),
                shape(fill, 11, edge), shape(WHITE, 11, 0));
    }

    private void control(Button button, CharSequence label) {
        button.setText(label);
        button.setAllCaps(false);
        button.setGravity(Gravity.CENTER);
        button.setTextSize(14);
        button.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setMinHeight(dp(48));
        button.setMinimumHeight(dp(48));
        button.setPadding(dp(10), dp(8), dp(10), dp(8));
    }

    public Button action(CharSequence label, boolean primary, Runnable clicked) {
        Button button = new Button(activity);
        control(button, label);
        StateListDrawable fills = new StateListDrawable();
        fills.addState(new int[]{-android.R.attr.state_enabled}, shape(0xffe9efec, 11, LINE));
        fills.addState(new int[]{}, touch(primary ? GREEN : WHITE, primary ? 0 : LINE));
        button.setBackground(fills);
        button.setStateListAnimator(null);
        button.setTextColor(new ColorStateList(
                new int[][]{{-android.R.attr.state_enabled}, {}},
                new int[]{MUTED, primary ? WHITE : GREEN}));
        button.setOnClickListener(view -> clicked.run());
        return button;
    }

    public void status(TextView title, TextView detail, LinearLayout card, String message, boolean pending) {
        AttendanceStatus kind = AttendanceStatus.classify(message, pending);
        int fill = switch (kind) {
            case MARKED, CONNECTED -> MINT;
            case ALREADY_MARKED, PENDING -> 0xfffbf0db;
            case NOT_MARKED -> 0xfffbe9ec;
            default -> WHITE;
        };
        int color = switch (kind) {
            case MARKED, CONNECTED -> GREEN;
            case ALREADY_MARKED, PENDING -> 0xff754e16;
            case NOT_MARKED -> 0xff902d40;
            default -> INK;
        };
        card.setBackground(shape(fill, 16, LINE));
        title.setTextColor(color);
        title.setText(kind.title);
        String reason = kind.detail(message);
        detail.setText(reason);
        detail.setVisibility(reason.isEmpty() ? View.GONE : View.VISIBLE);
    }

    public final class Direction extends RadioGroup {
        private final RadioButton arrival;
        private final RadioButton departure;

        public Direction() {
            super(AttendanceUi.this.activity);
            setOrientation(HORIZONTAL);
            setContentDescription("Attendance direction");
            arrival = option("IN · Check in");
            departure = option("OUT · Check out");
            check(arrival.getId());
        }

        private RadioButton option(String label) {
            RadioButton button = new RadioButton(activity);
            button.setId(View.generateViewId());
            control(button, label);
            button.setButtonDrawable(null);
            StateListDrawable background = new StateListDrawable();
            background.addState(new int[]{android.R.attr.state_checked}, touch(MINT, GREEN));
            background.addState(new int[]{}, touch(WHITE, LINE));
            button.setBackground(background);
            button.setTextColor(new ColorStateList(
                    new int[][]{{-android.R.attr.state_enabled}, {android.R.attr.state_checked}, {}},
                    new int[]{MUTED, GREEN, INK}));
            RadioGroup.LayoutParams lp = new RadioGroup.LayoutParams(0, -2, 1);
            if (getChildCount() != 0) lp.setMarginStart(dp(7));
            addView(button, lp);
            return button;
        }

        public String value() { return getCheckedRadioButtonId() == departure.getId() ? "out" : "in"; }

        public void setSelection(String value) { check("out".equals(value) ? departure.getId() : arrival.getId()); }

        @Override public void setEnabled(boolean enabled) {
            super.setEnabled(enabled);
            if (arrival != null) arrival.setEnabled(enabled);
            if (departure != null) departure.setEnabled(enabled);
        }
    }

    public View scanTarget(int color) {
        View glyph = new View(activity) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas canvas) {
                super.onDraw(canvas);
                float size = Math.min(getWidth(), getHeight());
                if (size == 0) return;
                canvas.save();
                canvas.translate((getWidth() - size) / 2, (getHeight() - size) / 2);
                canvas.scale(size / 24, size / 24);
                paint.setColor(color);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(1.5f);
                paint.setStrokeCap(Paint.Cap.ROUND);
                for (int i = 0; i < 4; i++) {
                    canvas.drawLine(4, 9, 4, 4, paint);
                    canvas.drawLine(4, 4, 9, 4, paint);
                    canvas.rotate(90, 12, 12);
                }
                canvas.drawLine(5, 12, 19, 12, paint);
                canvas.restore();
            }
        };
        glyph.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return glyph;
    }
}
