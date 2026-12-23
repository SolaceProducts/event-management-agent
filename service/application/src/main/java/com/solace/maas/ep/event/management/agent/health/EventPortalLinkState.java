package com.solace.maas.ep.event.management.agent.health;

import com.solace.messaging.MessagingService;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.extern.slf4j.Slf4j;

import java.util.concurrent.atomic.AtomicInteger;

import static com.solace.maas.ep.common.metrics.ObservabilityConstants.MAAS_EMA_EVMR_CONNECTED;

@Slf4j
public class EventPortalLinkState {

    private final AtomicInteger connected;

    public EventPortalLinkState(MessagingService messagingService, MeterRegistry meterRegistry) {
        connected = new AtomicInteger(messagingService.isConnected() ? 1 : 0);
        messagingService.addReconnectionAttemptListener(event -> {
            if (connected.getAndSet(0) == 1) {
                log.warn("Lost the connection to Event Portal, reconnecting: {}", reason(event));
            }
        });
        messagingService.addReconnectionListener(event -> {
            if (connected.getAndSet(1) == 0) {
                log.info("Reconnected to Event Portal");
            }
        });
        messagingService.addServiceInterruptionListener(event -> {
            connected.set(0);
            log.error("Connection to Event Portal ended: {}", reason(event));
        });
        Gauge.builder(MAAS_EMA_EVMR_CONNECTED, connected, AtomicInteger::get)
                .description("1 when the connection to Event Portal is up, 0 when it is down")
                .register(meterRegistry);
    }

    private static String reason(MessagingService.ServiceEvent event) {
        if (event.getCause() != null) {
            return event.getCause().getMessage();
        }
        return event.getMessage();
    }

    public boolean isConnected() {
        return connected.get() == 1;
    }
}
