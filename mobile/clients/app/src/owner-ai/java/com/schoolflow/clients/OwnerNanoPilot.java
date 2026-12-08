package com.schoolflow.clients;

import com.google.common.util.concurrent.ListenableFuture;
import com.google.mlkit.genai.common.FeatureStatus;
import com.google.mlkit.genai.prompt.GenerateContentRequest;
import com.google.mlkit.genai.prompt.GenerateContentResponse;
import com.google.mlkit.genai.prompt.Generation;
import com.google.mlkit.genai.prompt.TextPart;
import com.google.mlkit.genai.prompt.java.GenerativeModelFutures;
import java.util.concurrent.ExecutionException;
import java.util.function.Consumer;

/** Uses the phone's installed Android model, never a cloud model or download. */
public final class OwnerNanoPilot implements OwnerDeviceAi {
    private final GenerativeModelFutures model = GenerativeModelFutures.from(Generation.INSTANCE.getClient());

    private static <T> void deliver(ListenableFuture<T> future, Consumer<T> callback) {
        future.addListener(() -> {
            T value = null;
            try { value = future.get(); }
            catch (InterruptedException stopped) { Thread.currentThread().interrupt(); }
            catch (ExecutionException | RuntimeException ignored) { }
            callback.accept(value);
        }, Runnable::run);
    }

    @Override public void check(Consumer<Boolean> callback) {
        deliver(model.checkStatus(), status -> callback.accept(status != null && status == FeatureStatus.AVAILABLE));
    }

    @Override public void select(String prompt, Consumer<String> callback) {
        GenerateContentRequest.Builder request = new GenerateContentRequest.Builder(new TextPart(prompt));
        request.setTemperature(0f);
        request.setCandidateCount(1);
        request.setMaxOutputTokens(8);
        deliver(model.generateContent(request.build()), (GenerateContentResponse response) -> {
            if (response == null || response.getCandidates().isEmpty()) {
                callback.accept(null);
                return;
            }
            callback.accept(response.getCandidates().get(0).getText());
        });
    }
}
