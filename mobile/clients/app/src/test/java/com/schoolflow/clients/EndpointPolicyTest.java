package com.schoolflow.clients;
import org.junit.Test;
import static org.junit.Assert.*;
public class EndpointPolicyTest {
 @Test public void exactSecureOriginOnly(){assertTrue(EndpointPolicy.allowed("https://schoolflow-phase1.onrender.com/workspace/dashboard"));for(String url:new String[]{"http://schoolflow-phase1.onrender.com","https://schoolflow-phase1.onrender.com.evil.invalid","https://schoolflow-phase1.onrender.com@evil.invalid","https://evil.invalid@schoolflow-phase1.onrender.com","file:///data/a","javascript:alert(1)","https://schoolflow-phase1.onrender.com:444/x","https://schoolflow-phase1.onrender.com\\@evil.invalid"})assertFalse(url,EndpointPolicy.allowed(url));}
 @Test public void dictationIsOnlyAvailableOnTheOwnerReportPage(){
  String page=EndpointPolicy.BASE+"/owner-app/reports/ask";
  assertTrue(EndpointPolicy.reportQuestions("owner",page+"?campus=North"));
  assertFalse(EndpointPolicy.reportQuestions("teacher",page));
  assertFalse(EndpointPolicy.reportQuestions("owner",page+"/other"));
  assertFalse(EndpointPolicy.reportQuestions("owner",EndpointPolicy.BASE+"/owner-app"));
  assertFalse(EndpointPolicy.reportQuestions("owner","https://example.invalid/owner-app/reports/ask"));
 }
 @Test public void guideDictationRequiresTheOwnerAssistantAndItsOwnSecureFrame(){
  String tool=EndpointPolicy.BASE+"/owner-app/open/assistant?campus=North";
  String guide=EndpointPolicy.BASE+"/workspace/assistant?owner_embed=1";
  assertTrue(EndpointPolicy.guideDictation("owner",tool,tool));
  assertTrue(EndpointPolicy.guideDictation("owner",tool,guide));
  assertFalse(EndpointPolicy.guideDictation("teacher",tool,guide));
  assertFalse(EndpointPolicy.guideDictation("owner",guide,guide));
  assertFalse(EndpointPolicy.guideDictation("owner",tool,EndpointPolicy.BASE+"/workspace/assistant/history"));
  assertFalse(EndpointPolicy.guideDictation("owner",tool,EndpointPolicy.BASE+"/owner-app/reports/ask"));
  assertFalse(EndpointPolicy.guideDictation("owner",tool,"https://example.invalid/workspace/assistant"));
  assertFalse(EndpointPolicy.guideDictation("owner",tool,"http://schoolflow-phase1.onrender.com/workspace/assistant"));
 }
 @Test public void externalLinksNeedSafeSchemes(){
  for(String url:new String[]{"https://example.invalid/pay","tel:+923001234567","mailto:school@example.invalid"})assertTrue(url,EndpointPolicy.external(url));
  for(String url:new String[]{"javascript:alert(1)","intent://evil","file:///private","http://example.invalid","https://secret@example.invalid/pay","mailto:a@example.invalid%0d%0abcc:other@example.invalid"})assertFalse(url,EndpointPolicy.external(url));
 }
}
