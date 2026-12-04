package com.schoolflow.gate;
import android.app.*;
import android.os.*;
import android.content.*;
import android.graphics.Color;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.*;
import org.opencv.android.*;
import org.opencv.core.Mat;
import com.schoolflow.mobile.PullToRefresh;
import com.schoolflow.mobile.AttendanceUi;
import com.schoolflow.mobile.OpeningScreen;
import com.schoolflow.mobile.PasswordVisibility;

/** Attended face gate: recognizing a face never silently posts attendance. */
public class MainActivity extends CameraActivity implements CameraBridgeViewBase.CvCameraViewListener2 {
 private static final int LOCK_REQUEST=731;
 private final Handler ui=new Handler(Looper.getMainLooper());
 private final ExecutorService worker=Executors.newSingleThreadExecutor();
 private final ExecutorService initializer=Executors.newSingleThreadExecutor();
 private final AtomicBoolean busy=new AtomicBoolean(false);
 private final RecognitionPolicy.Stable stable=new RecognitionPolicy.Stable();
 private final Map<String,Long> confirmedAt=new HashMap<>();
 private Vault vault;private volatile FaceEngine engine;private OpeningScreen opening;
 private volatile List<RecognitionPolicy.Identity> known=Collections.emptyList();
 private AttendanceUi style;
 private JavaCameraView camera;private TextView status,statusTitle,personText,detail,gateLabel,previewLabel;
 private LinearLayout statusCard,faceTools,previewPlaceholder;
 private Button start,confirm,qrModeButton,cancelRetry;
 private AttendanceUi.Direction direction;
 private volatile boolean running=false,visible=false,connected=false,clockOK=false;
 private volatile String marks="";
 /** Publish each camera result atomically; never mix a new identity with an
  * earlier frame's stability flag or timestamp across camera/UI threads. */
 private static final class Observation {
  final float[] feature;final RecognitionPolicy.Match match;final long capturedAt;final boolean stable;
  Observation(float[] feature,RecognitionPolicy.Match match,long capturedAt,boolean stable){this.feature=feature;this.match=match;this.capturedAt=capturedAt;this.stable=stable;}
 }
 private volatile Observation observation=new Observation(null,null,0,false);
 private volatile boolean readEnrollmentQr;private volatile EditText enrollmentQrTarget;
 private static final java.util.regex.Pattern ATTENDANCE_QR =
     java.util.regex.Pattern.compile("schoolflow:(student|employee):[a-f0-9]{64}");
 private volatile boolean qrAttendance;
 private volatile long qrCaptureSession;
 private String lastSubmittedQr="", lastSubmittedQrDirection="";
 private long lastQrSubmission;
 private long processedAt,lastContact;private Runnable protectedAction;
 private final Runnable poll=new Runnable(){public void run(){if(!visible)return;if(opening!=null&&opening.visible()){ui.postDelayed(this,1000);return;}try{if(vault!=null&&vault.pending()!=null)deliver();else if(vault!=null&&(!contactValid()||SystemClock.elapsedRealtime()-lastContact>40000))heartbeat();}catch(Exception e){show("Protected storage error. Reconnect only after reviewing local data.");}ui.postDelayed(this,15000);}};
 private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
 private TextView text(String value,int size){TextView v=new TextView(this);v.setText(value);v.setTextSize(size);v.setTextColor(Color.rgb(39,39,42));v.setPadding(dp(8),dp(7),dp(8),dp(7));return v;}
 private Button button(String value,Runnable action){Button b=new Button(this);b.setText(value);b.setAllCaps(false);b.setOnClickListener(v->action.run());return b;}
 private void show(String value){ui.post(()->{if(!isFinishing()&&!isDestroyed())renderStatus(value);});}
 private void renderStatus(String value){
  boolean pending=false;
  try{pending=vault!=null&&vault.pending()!=null;}catch(Exception ignored){}
  cancelRetry.setVisibility(pending?View.VISIBLE:View.GONE);
  if(value.startsWith("Gate connected ·")){
   gateLabel.setText(value);
   if (!pending && status.length()==0) style.status(statusTitle,status,statusCard,"Ready for your first scan.",false);
   return;
  }
  if(!connected||!clockOK)gateLabel.setText("Gate not verified");
  style.status(statusTitle,status,statusCard,value,pending);
 }
 private void resetFace(){observation=new Observation(null,null,0,false);stable.reset();ui.post(()->{if(confirm!=null)confirm.setEnabled(false);});}
 private boolean contactValid(){return connected&&clockOK&&SystemClock.elapsedRealtime()-lastContact<80000;}
 @Override public void onCreate(Bundle saved){
  super.onCreate(saved);
  style=new AttendanceUi(this);style.colorSystemBars();
  LinearLayout root=style.column();root.setBackgroundColor(AttendanceUi.CANVAS);
  root.setOnApplyWindowInsetsListener((v,insets)->{
   v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
   return insets;
  });
  root.addView(style.header(getString(R.string.app_name),BuildConfig.GATE_SCHOOL_CODE.isEmpty()
      ?"School gate":BuildConfig.GATE_SCHOOL_CODE));
  if(BuildConfig.DEBUG)root.addView(text("Fictional trial only · "+EndpointPolicy.BASE,12));

  boolean portrait=getResources().getConfiguration().orientation!=android.content.res.Configuration.ORIENTATION_LANDSCAPE;
  LinearLayout body=new LinearLayout(this);
  body.setOrientation(portrait?LinearLayout.VERTICAL:LinearLayout.HORIZONTAL);
  FrameLayout preview=new FrameLayout(this);
  preview.setBackgroundColor(AttendanceUi.DEEP);
  camera=new JavaCameraView(this,CameraBridgeViewBase.CAMERA_ID_FRONT);
  camera.setVisibility(View.VISIBLE);camera.setMaxFrameSize(640,480);camera.setCvCameraViewListener(this);
  preview.addView(camera,new FrameLayout.LayoutParams(-1,-1));
  previewPlaceholder=style.column();
  previewPlaceholder.setGravity(Gravity.CENTER);
  previewPlaceholder.setBackgroundColor(AttendanceUi.DEEP);
  previewPlaceholder.addView(style.scanTarget(0xffa6d8c6),new LinearLayout.LayoutParams(dp(52),dp(52)));
  previewLabel=style.text("Camera off",15,Color.WHITE,true);
  previewPlaceholder.addView(previewLabel);
  preview.addView(previewPlaceholder,new FrameLayout.LayoutParams(-1,-1));
  LinearLayout.LayoutParams previewSize=portrait?new LinearLayout.LayoutParams(-1,0,0.33f):new LinearLayout.LayoutParams(0,-1,1);
  body.addView(preview,previewSize);

  LinearLayout panel=style.column();
  panel.setPadding(dp(14),dp(12),dp(14),dp(18));
  LinearLayout controls=style.card();
  controls.addView(style.heading("Mark attendance",17));
  gateLabel=style.text("Gate not verified",12,AttendanceUi.MUTED,false);
  style.add(controls,gateLabel,2);
  direction=style.new Direction();
  if(saved!=null)direction.setSelection(saved.getString("selected_direction","in"));
  direction.setOnCheckedChangeListener((group,id)->{qrCaptureSession++;resetFace();updateCameraLabel();});
  style.add(controls,direction,8);
  start=style.action("Start camera",true,()->{if(running)stopCamera();else startCamera();});
  style.add(controls,start,7);
  detail=style.text("",12,AttendanceUi.MUTED,false);
  style.add(controls,detail,6);
  style.add(panel,controls,0);

  statusCard=style.card();
  statusTitle=style.heading("Attendance status",16);
  status=style.text("",13,AttendanceUi.MUTED,false);
  status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
  statusCard.addView(statusTitle);
  style.add(statusCard,status,4);
  personText=style.text("",14,AttendanceUi.INK,true);
  style.add(statusCard,personText,4);
  confirm=style.action("Confirm identity & mark",true,this::confirmIdentity);
  confirm.setEnabled(false);
  style.add(statusCard,confirm,7);
  cancelRetry=style.action("Cancel pending submission",false,()->protect(this::cancelPending));
  cancelRetry.setVisibility(View.GONE);
  style.add(statusCard,cancelRetry,6);
  style.add(panel,statusCard,9);

  LinearLayout settings=style.card();
  settings.addView(style.heading("Gate tools",16));
  style.add(settings,style.action("Connection settings",false,()->protect(this::connectionDialog)),6);
  style.add(settings,style.action("Retry connection or pending scan",false,()->{
   try{if(vault!=null&&vault.pending()!=null)deliver();else heartbeat();}
   catch(Exception e){show("Cannot read protected storage.");}
  }),6);
  qrModeButton=style.action("Switch attendance mode",false,()->switchAttendanceMode(!qrAttendance));
  style.add(settings,qrModeButton,6);
  faceTools=style.column();
  style.add(faceTools,style.action("Enroll a face",false,()->protect(this::enrollmentDialog)),6);
  style.add(faceTools,style.action("Manage face enrollments",false,()->protect(this::manageDialog)),6);
  settings.addView(faceTools);
  style.add(panel,settings,9);
  body.addView(new PullToRefresh(scroll(panel),()->visible&&vault!=null&&!busy.get(),this::heartbeat),
          portrait?new LinearLayout.LayoutParams(-1,0,0.67f):new LinearLayout.LayoutParams(0,-1,1));
  root.addView(body,new LinearLayout.LayoutParams(-1,0,1));
  opening=new OpeningScreen(this,root);
  switchAttendanceMode(BuildConfig.GATE_SCHOOL_SCOPE.isEmpty());
  opening.awaitReady(EndpointPolicy.BASE,()->{opening.dismiss();if(BuildConfig.CHECK_FOR_UPDATES)AppUpdates.check(this);},()->{});
  try{vault=new Vault(this);known=vault.people();renderStatus(vault.lastResult());}catch(Exception e){renderStatus("Protected storage cannot be opened. Attendance is paused.");start.setEnabled(false);return;}
  initializer.execute(()->{
   try{if(!OpenCVLoader.initLocal())throw new IllegalStateException();engine=new FaceEngine(this);show("Models ready. Connect a private institute gate; set a device screen lock before enrollment.");}
   catch(Exception|LinkageError e){show("Face engine could not start. This device or build needs verification.");}
  });
 }
 @Override protected List<? extends CameraBridgeViewBase> getCameraViewList(){return camera==null?Collections.emptyList():Collections.singletonList(camera);}
 @Override public void onResume(){super.onResume();visible=true;ui.removeCallbacks(poll);ui.postDelayed(poll,1000);}
 @Override public void onPause(){visible=false;ui.removeCallbacks(poll);stopCamera();super.onPause();}
 @Override public void onDestroy(){if(opening!=null)opening.close();if(camera!=null)camera.disableView();worker.shutdown();initializer.shutdown();super.onDestroy();}
 private void switchAttendanceMode(boolean useQr){
  stopCamera();
  qrAttendance=useQr;
  boolean hasRearCamera=getPackageManager().hasSystemFeature(android.content.pm.PackageManager.FEATURE_CAMERA);
  camera.setCameraIndex(useQr&&hasRearCamera?CameraBridgeViewBase.CAMERA_ID_BACK:CameraBridgeViewBase.CAMERA_ID_FRONT);
  qrModeButton.setText(useQr?"Switch to Face Attendance":"Switch to QR Attendance");
  faceTools.setVisibility(useQr?View.GONE:View.VISIBLE);
  personText.setVisibility(useQr?View.GONE:View.VISIBLE);
  updateCameraLabel();
  personText.setText(useQr?"Student, teacher and staff QR attendance":"One clear face at a time.");
  detail.setText(useQr?"Present an InstituteAxis student or staff QR card. Wait for the result before scanning another card.":"Verify the person and confirm the selected direction. Use fictional identities until physical testing is complete.");
  confirm.setVisibility(useQr?View.GONE:View.VISIBLE);
 }
 private void startCamera(){
  if(engine==null){show("Wait for the face engine to load.");return;}
  running=true;resetFace();camera.enableView();getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);updateCameraLabel();
 }
 private void stopCamera(){running=false;qrCaptureSession++;resetFace();if(camera!=null)camera.disableView();getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);if(start!=null)updateCameraLabel();}
 private void updateCameraLabel(){
  if(start==null||previewPlaceholder==null)return;
  start.setText(running?"Stop camera":qrAttendance?("out".equals(direction.value())?"Start OUT scanner":"Start IN scanner"):"Start face camera");
  previewPlaceholder.setVisibility(running?View.GONE:View.VISIBLE);
  previewLabel.setText(qrAttendance?"QR scanner off":"Camera off");
 }
 @Override protected void onSaveInstanceState(Bundle state){
  super.onSaveInstanceState(state);state.putString("selected_direction",direction.value());
 }
 public void onCameraViewStarted(int width,int height){}
 public void onCameraViewStopped(){resetFace();}
 public Mat onCameraFrame(CameraBridgeViewBase.CvCameraViewFrame frame){
  Mat rgba=frame.rgba();long now=SystemClock.elapsedRealtime();
  if(!running||engine==null||now-processedAt<500)return rgba;processedAt=now;
  try {
   long session=qrCaptureSession;
   if(qrAttendance){
    String token=engine.readQr(rgba);
    if(token!=null&&ATTENDANCE_QR.matcher(token).matches()){
     ui.post(()->submitAttendanceQr(token,session,now));
    }
    return rgba;
   }
   if(readEnrollmentQr&&enrollmentQrTarget!=null){
    EditText target=enrollmentQrTarget;String qr=engine.readQr(rgba);
    if(qr.matches("schoolflow:(student|employee):[a-f0-9]{64}")){readEnrollmentQr=false;ui.post(()->{if(enrollmentQrTarget==target){target.setText(qr);show("Identity QR read. Press Verify card before enrolling the face.");}});}
   }
   float[] current=engine.extract(rgba);
   RecognitionPolicy.Match found=current==null?null:RecognitionPolicy.match(current,known);
   observation=new Observation(current,found,now,stable.observe(found==null?null:found.identity.key(),now));
   ui.post(()->{
    if(!visible)return;
    personText.setText(found==null?(current==null?"Show one clear face.":"Face not enrolled / match uncertain."):found.identity.label+" · "+found.identity.kind+" #"+found.identity.id);
    confirm.setEnabled(canConfirm());
   });
  }catch(Exception e){resetFace();show("This camera frame could not be recognized. No attendance was marked.");}
  return rgba;
 }
 private boolean canConfirm(){return canConfirm(observation);}
 private boolean canConfirm(Observation frame){
  if(qrAttendance||!visible||!running||!contactValid()||!frame.stable||frame.match==null||SystemClock.elapsedRealtime()-frame.capturedAt>1500||busy.get())return false;
  String dir=direction.value();
  if(!marks.equals("both")&&!marks.equals(dir))return false;
  try{return vault!=null&&vault.pending()==null;}catch(Exception e){return false;}
 }
 private void submitAttendanceQr(String token,long session,long capturedAt){
  if(!qrAttendance||!visible||!running||session!=qrCaptureSession
      ||SystemClock.elapsedRealtime()-capturedAt>1500||busy.get()||vault==null)return;
  if(!contactValid()){show("Reconnect the registered gate before scanning.");return;}
  String dir=direction.value();
  if(!marks.equals("both")&&!marks.equals(dir)){
   show("This gate cannot mark the selected IN or OUT direction.");return;
  }
  long now=SystemClock.elapsedRealtime();
  if(token.equals(lastSubmittedQr)&&dir.equals(lastSubmittedQrDirection)
      &&now-lastQrSubmission<10000)return;
  try{
   if(vault.pending()!=null)return;
   JSONObject body=new JSONObject()
       .put("event_id",UUID.randomUUID().toString().replace("-",""))
       .put("qr_token",token).put("direction",dir)
       .put("occurred_at",Instant.now().toString());
   vault.queue(body);
   lastSubmittedQr=token;
   lastSubmittedQrDirection=dir;
   lastQrSubmission=now;
   show("Submitting "+dir.toUpperCase(Locale.ROOT)+" attendance…");
   deliver();
  }catch(Exception e){show("Submission was not saved locally. No new mark was sent.");}
 }
 private void confirmIdentity(){
  Observation frame=observation;
  if(!canConfirm(frame)){show("Keep the same recognized person visible and reconnect if required.");return;}
  RecognitionPolicy.Match found=frame.match;String dir=direction.value();String key=found.identity.key()+":"+dir;long clock=SystemClock.elapsedRealtime();
  if(clock-confirmedAt.getOrDefault(key,-30000L)<10000){show("This person/direction was just submitted. Check the result before repeating.");return;}
  new AlertDialog.Builder(this).setTitle("Verify "+found.identity.label).setMessage("Confirm this is "+found.identity.kind+" #"+found.identity.id+" and record "+dir.toUpperCase(Locale.ROOT)+"? A face score is not proof of a live person.").setNegativeButton("Cancel",null).setPositiveButton("Confirm",(dialog,which)->{
   Observation latest=observation;
   if(!canConfirm(latest)||!latest.match.identity.key().equals(found.identity.key())||!latest.match.identity.binding.equals(found.identity.binding)||!direction.value().equals(dir)){show("The recognized face changed or disappeared. Try again.");return;}
   try{
    JSONObject body=new JSONObject().put("event_id",UUID.randomUUID().toString().replace("-","")).put("qr_token",found.identity.qrToken).put("identity_binding",found.identity.binding).put("direction",dir).put("occurred_at",Instant.now().toString());
    vault.queue(body);confirmedAt.put(key,SystemClock.elapsedRealtime());resetFace();show("Submitting attendance…");deliver();
   }catch(Exception e){show("Submission was not saved locally. No new mark was sent.");}
  }).show();
 }
 private void protect(Runnable action){
  if(vault==null)return;
  if(protectedAction!=null)return;
  KeyguardManager manager=(KeyguardManager)getSystemService(KEYGUARD_SERVICE);
  if(manager==null||!manager.isDeviceSecure()){new AlertDialog.Builder(this).setTitle("Set a device screen lock").setMessage("Connection changes and enrollment require this tablet’s PIN, pattern or password.").setNegativeButton("Cancel",null).setPositiveButton("Open security settings",(d,w)->startActivity(new Intent(android.provider.Settings.ACTION_SECURITY_SETTINGS))).show();return;}
  Intent intent=manager.createConfirmDeviceCredentialIntent(getString(R.string.app_name)+" administrator","Unlock this device to manage connection or face enrollment.");
  if(intent==null){show("A secure device credential is required.");return;}
  protectedAction=action;startActivityForResult(intent,LOCK_REQUEST);
 }
 @Override protected void onActivityResult(int request,int result,Intent data){super.onActivityResult(request,result,data);if(request==LOCK_REQUEST){Runnable action=protectedAction;protectedAction=null;if(result==RESULT_OK&&action!=null)action.run();else show("Administrator action cancelled.");}}
 private EditText input(LinearLayout box,String hint,String value,int type){EditText e=new EditText(this);e.setHint(hint);e.setText(value);e.setInputType(type);e.setSaveEnabled(false);e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);PasswordVisibility.addField(box,e,Color.rgb(20,92,70));return e;}
 private LinearLayout form(){LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(18),dp(8),dp(18),dp(8));return box;}
 private ScrollView scroll(View box){ScrollView s=new ScrollView(this);s.addView(box);return s;}
 private void connectionDialog(){
  if(busy.get()){show("Wait for the current request to finish.");return;}
  try{
   JSONObject old=vault.config();LinearLayout box=form();box.addView(text("InstituteAxis server: "+EndpointPolicy.BASE,14));
   String schoolCode=BuildConfig.GATE_SCHOOL_CODE;
   EditText code=input(box,"Private institute code",schoolCode.isEmpty()?(old==null?"":old.getString("code")):schoolCode,InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
   if(!schoolCode.isEmpty())code.setEnabled(false);
   EditText device=input(box,"Registered gate ID",old==null?"":String.valueOf(old.getInt("device")),InputType.TYPE_CLASS_NUMBER);
   EditText token=input(box,"Device connection key",old==null?"":old.getString("token"),InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
   box.addView(text("Use the connection key issued for this gate. Changing institute or gate clears this device’s local face enrollment and pending mark after confirmation.",14));
   AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Connect "+getString(R.string.app_name)).setView(scroll(box)).setNegativeButton("Cancel",null).setPositiveButton("Save connection",null).create();dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
    try {
     String school=code.getText().toString().trim().toUpperCase(Locale.ROOT),secret=token.getText().toString().trim();int id=Integer.parseInt(device.getText().toString());EndpointPolicy.validate(EndpointPolicy.BASE,school,id,secret);
     Runnable save=()->{try{if(busy.get())throw new IllegalStateException();vault.configure(school,id,secret);known=vault.people();connected=false;clockOK=false;resetFace();dialog.dismiss();heartbeat();}catch(Exception e){show("Connection was not changed. Resolve the current request and retry.");}};
     if(vault.scopeChanged(school,id))new AlertDialog.Builder(this).setTitle("Clear previous gate data?").setMessage("Local face enrollment and any pending mark will be cleared. This does not undo attendance already received by the previous institute.").setNegativeButton("Cancel",null).setPositiveButton("Clear & reconnect",(a,b)->save.run()).show();else save.run();
    }catch(Exception e){show("Enter a private institute code, positive gate ID and valid connection key.");}
   }));dialog.show();
  }catch(Exception e){show("Cannot open protected connection settings.");}
 }
 private void enrollmentDialog(){
  if(!contactValid()){show("Verify the connection and automatic device time before enrollment.");return;}
  if(qrAttendance)switchAttendanceMode(false);
  startCamera();LinearLayout box=form();
  EditText qr=input(box,"InstituteAxis student / employee QR value","",InputType.TYPE_CLASS_TEXT);
  enrollmentQrTarget=qr;JSONObject[] verified={null};ArrayList<float[]> samples=new ArrayList<>();long[] sampled={0};
  TextView identity=text("Scan or paste this person's InstituteAxis identity QR, then verify the card.",15);box.addView(identity);
  box.addView(button("Read identity QR from camera",()->{readEnrollmentQr=true;show("Hold the InstituteAxis identity QR clearly in front of the camera.");}));
  CheckBox permission=new CheckBox(this);permission.setText("I verified this person and permission to enroll their face on this school device.");box.addView(permission);
  TextView count=text("After card verification, remove the card and capture three live samples of the same person.",14);box.addView(count);
  qr.addTextChangedListener(new android.text.TextWatcher(){public void beforeTextChanged(CharSequence s,int a,int c,int d){}public void onTextChanged(CharSequence s,int a,int b,int c){verified[0]=null;samples.clear();identity.setText("Card changed; verify it again.");}public void afterTextChanged(android.text.Editable e){}});
  box.addView(button("Verify card with InstituteAxis",()->{
   String value=qr.getText().toString().trim();
   if(!value.matches("schoolflow:(student|employee):[a-f0-9]{64}")||!contactValid()){identity.setText("Use a InstituteAxis identity QR and verified gate connection.");return;}
   if(!busy.compareAndSet(false,true)){identity.setText("Wait for the current request.");return;}
   worker.execute(()->{
    try{
     JSONObject config=vault.config();GateApi.Reply reply=new GateApi().post(config,"identity",new JSONObject().put("qr_token",value));
     if(reply.code!=200||!reply.json.getString("scope_id").equals(config.getString("scope_id")))throw new SecurityException();
     JSONObject record=new JSONObject(reply.json.toString()).put("qr_token",value);
     ui.post(()->{if(enrollmentQrTarget==qr&&qr.getText().toString().trim().equals(value)){verified[0]=record;samples.clear();identity.setText(record.optString("name")+" · "+record.optString("person_kind")+" #"+record.optInt("person_id"));count.setText("Identity verified. Capture three clear samples of this same person.");}});
    }catch(Exception e){ui.post(()->{if(enrollmentQrTarget==qr)identity.setText("Identity could not be verified for this school/gate. No face enrollment saved.");});}
    finally{busy.set(false);}
   });
  }));
  box.addView(button("Capture face sample",()->{
   Observation latest=observation;float[] current=latest.feature;
   if(verified[0]==null||current==null||SystemClock.elapsedRealtime()-latest.capturedAt>1500||SystemClock.elapsedRealtime()-sampled[0]<600){count.setText("Verify the card, remove it, and keep one clear live face visible.");return;}
   if(!samples.isEmpty()&&RecognitionPolicy.cosine(samples.get(0),current)<RecognitionPolicy.THRESHOLD){samples.clear();count.setText("Samples did not match the same person. Start again.");return;}
   if(samples.size()<3){samples.add(current.clone());sampled[0]=SystemClock.elapsedRealtime();}count.setText(samples.size()+" / 3 samples captured.");
  }));
  AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Enroll verified identity").setView(scroll(box)).setNegativeButton("Cancel",null).setPositiveButton("Save local enrollment",null).create();
  dialog.setOnDismissListener(d->{readEnrollmentQr=false;if(enrollmentQrTarget==qr)enrollmentQrTarget=null;});
  dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
   try{
    if(!permission.isChecked()||samples.size()!=3||!contactValid()||verified[0]==null)throw new IllegalArgumentException();
    JSONObject person=verified[0];
    if(!person.getString("scope_id").equals(vault.config().getString("scope_id")))throw new SecurityException();
    RecognitionPolicy.Identity value=new RecognitionPolicy.Identity(person.getString("person_kind"),person.getInt("person_id"),person.getString("name"),person.getString("qr_token"),person.getString("identity_binding"),samples);
   RecognitionPolicy.Identity duplicate=RecognitionPolicy.enrollmentConflict(value,known);
    if(duplicate!=null){count.setText("This face resembles another enrolled identity. Review both; do not assign it again.");return;}
    vault.enroll(value);known=vault.people();resetFace();dialog.dismiss();show("Verified local face enrollment saved. Validate recognition with fictional trials first.");
   }catch(Exception e){count.setText("Verify the current card/connection, permission and all three samples.");}
  }));dialog.show();
 }
 private void manageDialog(){
  try{
   List<RecognitionPolicy.Identity> people=vault.people();String[] labels=new String[people.size()];for(int i=0;i<people.size();i++)labels[i]=people.get(i).label+" · "+people.get(i).key();
   new AlertDialog.Builder(this).setTitle("Local face enrollment ("+people.size()+")").setItems(labels,(d,index)->new AlertDialog.Builder(this).setTitle("Delete local enrollment?").setMessage("This stops local recognition for "+people.get(index).label+". It does not undo saved attendance.").setNegativeButton("Cancel",null).setPositiveButton("Delete",(a,b)->{try{vault.remove(people.get(index).key());known=vault.people();resetFace();show("Local enrollment deleted.");}catch(Exception e){show("Enrollment was not deleted.");}}).show()).setNegativeButton("Close",null).show();
  }catch(Exception e){show("Cannot read protected enrollments.");}
 }
 private void cancelPending(){
  if(busy.get()){show("Wait for the current request to finish.");return;}
  try{JSONObject pending=vault.pending();if(pending==null){show("No pending submission.");return;}new AlertDialog.Builder(this).setTitle("Cancel retry?").setMessage("A server may already have received this mark. Cancelling retry does not undo it. Check web scan history before a manual correction.").setNegativeButton("Keep pending",null).setPositiveButton("Cancel retry",(d,w)->{try{vault.finish(pending.getJSONObject("body").getString("event_id"),"Retry cancelled. Verify the web scan history.");show(vault.lastResult());}catch(Exception e){show("Cannot cancel this submission.");}}).show();}catch(Exception e){show("Cannot read the pending submission.");}
 }
 private void heartbeat(){
  if(vault==null||!visible||!busy.compareAndSet(false,true))return;
  worker.execute(()->{
   try{
    JSONObject config=vault.config();if(config==null){show("Connect your private institute gate first.");return;}
    GateApi.Reply reply=new GateApi().post(config,"heartbeat",new JSONObject().put("model",Build.MANUFACTURER+" "+Build.MODEL).put("client_version","InstituteAxis QR Attendance "+BuildConfig.VERSION_NAME));
    if(reply.code!=200){connected=false;clockOK=false;show("Connection refused ("+reply.code+"). Check the gate key/status.");return;}
    if(!reply.json.optString("scope_id").matches("[a-f0-9]{64}")){connected=false;clockOK=false;resetFace();show("Server enrollment update is required before this app can connect. Attendance is paused; ask the software owner to review the gate backend update.");return;}
    boolean changed=vault.bindScope(reply.json.getString("scope_id"));if(changed){known=vault.people();resetFace();connected=false;clockOK=false;show(vault.lastResult());return;}
    String state=reply.json.getString("status");marks=reply.json.getString("marks");lastContact=SystemClock.elapsedRealtime();clockOK=Math.abs(Duration.between(Instant.now(),OffsetDateTime.parse(reply.json.getString("server_time")).toInstant()).toMillis())<=60000;
    connected=state.equals("Pending")||state.equals("Approved");
    if(!clockOK)show("Correct automatic date/time on this device before marking.");
    else if(!connected)show("Gate is "+state+". Attendance is paused.");
    else show("Gate connected · "+config.getString("code")+" #"+config.getInt("device")+(qrAttendance?"":" · "+known.size()+" local identities."));
   }catch(Exception e){connected=false;clockOK=false;show("Connection unavailable. New attendance is paused; no face data was uploaded.");}
   finally{busy.set(false);ui.post(()->confirm.setEnabled(canConfirm()));}
  });
 }
 private void deliver(){
  if(vault==null||!visible||!busy.compareAndSet(false,true))return;
  worker.execute(()->{
   try{
    JSONObject pending=vault.pending();if(pending==null)return;JSONObject body=pending.getJSONObject("body"),config=vault.config();if(config==null)return;
    long age=System.currentTimeMillis()-pending.getLong("captured_ms");
    if(age< -60000||age>14*60*1000){vault.finish(body.getString("event_id"),"Pending event expired. Check web history and use manual attendance if necessary.");show(vault.lastResult());return;}
    GateApi.Reply check=new GateApi().post(config,"heartbeat",new JSONObject().put("model",Build.MODEL).put("client_version","InstituteAxis QR Attendance "+BuildConfig.VERSION_NAME));
    if(check.code!=200){connected=false;show("Cannot verify the gate before retry. Pending mark retained.");return;}
    String scope=check.json.getString("scope_id");
    if(!scope.equals(pending.getString("scope_id"))){vault.bindScope(scope);known=vault.people();resetFace();connected=false;clockOK=false;show(vault.lastResult());return;}
    String gateStatus=check.json.getString("status");
    if(!(gateStatus.equals("Pending")||gateStatus.equals("Approved"))){connected=false;show("Gate is paused. No pending mark was posted.");return;}
    if(Math.abs(Duration.between(Instant.now(),OffsetDateTime.parse(check.json.getString("server_time")).toInstant()).toMillis())>60000){connected=false;show("Correct device time before retrying the pending mark.");return;}
    GateApi.Reply reply=new GateApi().post(config,"events",body);
    if(reply.code==200||reply.code==201){
     String outcome=reply.json.getString("outcome");if(!Arrays.asList("Marked","Already marked","Not marked").contains(outcome))throw new IllegalStateException();
     String message=outcome+": "+reply.json.optString("reason","");vault.finish(body.getString("event_id"),message);show(message);
    }else if(reply.code==401||reply.code==403){connected=false;show("Gate authorization refused. Pending event retained; update the key or review status.");}
    else if(reply.code==409||reply.code==422||(reply.code>=300&&reply.code<400)){vault.finish(body.getString("event_id"),"Submission refused ("+reply.code+"). Verify web history before correcting manually.");show(vault.lastResult());}
    else show("Temporary server problem. The identical event remains pending for retry.");
   }catch(Exception e){connected=false;show("No confirmed reply. The exact event is retained privately for retry; new scans are paused.");}
   finally{busy.set(false);ui.post(()->confirm.setEnabled(canConfirm()));}
  });
 }
}
