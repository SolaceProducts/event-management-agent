package com.solace.maas.ep.event.management.agent.health;

import com.solace.messaging.MessagingService;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.boot.health.contributor.Status;

import static com.solace.maas.ep.common.metrics.ObservabilityConstants.MAAS_EMA_EVMR_CONNECTED;
import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class EventPortalLinkStateTest {

    private SimpleMeterRegistry meterRegistry;
    private EventPortalLinkState linkState;
    private EventPortalLinkHealthIndicator healthIndicator;
    private MessagingService.ReconnectionAttemptListener reconnecting;
    private MessagingService.ReconnectionListener reconnected;
    private MessagingService.ServiceInterruptionListener interrupted;

    @BeforeEach
    void setUp() {
        MessagingService messagingService = mock(MessagingService.class);
        when(messagingService.isConnected()).thenReturn(true);
        meterRegistry = new SimpleMeterRegistry();
        linkState = new EventPortalLinkState(messagingService, meterRegistry);
        healthIndicator = new EventPortalLinkHealthIndicator(linkState);

        ArgumentCaptor<MessagingService.ReconnectionAttemptListener> attempt =
                ArgumentCaptor.forClass(MessagingService.ReconnectionAttemptListener.class);
        ArgumentCaptor<MessagingService.ReconnectionListener> reconnect =
                ArgumentCaptor.forClass(MessagingService.ReconnectionListener.class);
        ArgumentCaptor<MessagingService.ServiceInterruptionListener> interruption =
                ArgumentCaptor.forClass(MessagingService.ServiceInterruptionListener.class);
        verify(messagingService).addReconnectionAttemptListener(attempt.capture());
        verify(messagingService).addReconnectionListener(reconnect.capture());
        verify(messagingService).addServiceInterruptionListener(interruption.capture());
        reconnecting = attempt.getValue();
        reconnected = reconnect.getValue();
        interrupted = interruption.getValue();
    }

    @Test
    void linkStartsUpWhenTheServiceIsConnected() {
        assertLink(true);
    }

    @Test
    void linkGoesDownWhileReconnectingAndRecovers() {
        reconnecting.onReconnecting(mock(MessagingService.ServiceEvent.class));
        assertLink(false);

        reconnected.onReconnected(mock(MessagingService.ServiceEvent.class));
        assertLink(true);
    }

    @Test
    void linkGoesDownWhenTheServiceIsInterrupted() {
        interrupted.onServiceInterrupted(mock(MessagingService.ServiceEvent.class));
        assertLink(false);
    }

    @Test
    void linkStartsDownWhenTheServiceIsNotConnected() {
        MessagingService disconnected = mock(MessagingService.class);
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EventPortalLinkState state = new EventPortalLinkState(disconnected, registry);

        assertThat(state.isConnected()).isFalse();
        assertThat(registry.get(MAAS_EMA_EVMR_CONNECTED).gauge().value()).isZero();
    }

    private void assertLink(boolean up) {
        assertThat(linkState.isConnected()).isEqualTo(up);
        assertThat(meterRegistry.get(MAAS_EMA_EVMR_CONNECTED).gauge().value()).isEqualTo(up ? 1.0 : 0.0);
        assertThat(healthIndicator.health().getStatus()).isEqualTo(up ? Status.UP : Status.DOWN);
    }
}
