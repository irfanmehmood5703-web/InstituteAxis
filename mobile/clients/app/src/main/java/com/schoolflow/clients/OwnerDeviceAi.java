package com.schoolflow.clients;

import java.util.function.Consumer;

/** Optional, owner-only pilot. Ordinary builds ship no model dependency. */
interface OwnerDeviceAi {
    void check(Consumer<Boolean> callback);
    void select(String prompt, Consumer<String> callback);

    static OwnerDeviceAi load(String role) {
        if (!"owner".equals(role)) return null;
        try {
            return (OwnerDeviceAi) Class.forName("com.schoolflow.clients.OwnerNanoPilot")
                    .getDeclaredConstructor().newInstance();
        } catch (ReflectiveOperationException | LinkageError | RuntimeException ignored) {
            return null;
        }
    }
}
