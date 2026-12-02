package com.schoolflow.clients;

import android.content.Context;
import android.content.SharedPreferences;
import com.google.firebase.FirebaseApp;
import com.google.firebase.messaging.FirebaseMessaging;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

/** Data-only wakeups. The existing authenticated feed determines all displayed content. */
public final class PushReceiver extends FirebaseMessagingService {
 static void activate(Context c){
  if(!BuildConfig.FCM_ENABLED||!NoticeJob.supported())return;
  try{
   if(FirebaseApp.getApps(c).isEmpty()&&FirebaseApp.initializeApp(c)==null)return;
   FirebaseMessaging.getInstance().setAutoInitEnabled(true);
   FirebaseMessaging.getInstance().getToken().addOnSuccessListener(token->save(c,token));
  }catch(RuntimeException ignored){/* Existing periodic notification checks remain available. */}
 }
 private static void save(Context c,String token){
  if(token==null||token.length()>4096||!token.matches("[A-Za-z0-9_:.~-]{20,4096}"))return;
  SharedPreferences p=c.getSharedPreferences("push_registration",MODE_PRIVATE);
  if(!token.equals(p.getString("token",""))){
   p.edit().putString("token",token).apply();
   NoticeJob.wake(c);
  }
 }
 @Override public void onNewToken(String token){if(BuildConfig.FCM_ENABLED)save(this,token);}
 @Override public void onMessageReceived(RemoteMessage message){
  if(BuildConfig.FCM_ENABLED&&"refresh".equals(message.getData().get("action")))NoticeJob.wake(this);
 }
}
