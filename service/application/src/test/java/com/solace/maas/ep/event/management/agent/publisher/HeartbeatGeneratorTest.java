package com.solace.maas.ep.event.management.agent.publisher;

import com.solace.maas.ep.event.management.agent.config.SolaceConfiguration;
import com.solace.maas.ep.event.management.agent.config.eventPortal.EventPortalProperties;
import com.solace.maas.ep.event.management.agent.health.EventPortalLinkState;
import com.solace.maas.ep.event.management.agent.plugin.publisher.SolacePublisher;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.info.BuildProperties;

import java.util.Properties;

import static com.solace.maas.ep.common.metrics.ObservabilityConstants.MAAS_EMA_HEARTBEAT_EVENT_SENT;
import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class HeartbeatGeneratorTest {

    private SolacePublisher solacePublisher;
    private EventPortalLinkState linkState;
    private SimpleMeterRegistry meterRegistry;
    private HeartbeatGenerator generator;

    @BeforeEach
    void setUp() {
        SolaceConfiguration solaceConfiguration = mock(SolaceConfiguration.class);
        when(solaceConfiguration.getTopicPrefix()).thenReturn("sc/ep/runtime/org/agent/");
        EventPortalProperties eventPortalProperties = mock(EventPortalProperties.class);
        when(eventPortalProperties.getOrganizationId()).thenReturn("org");
        when(eventPortalProperties.getRuntimeAgentId()).thenReturn("agent");
        solacePublisher = mock(SolacePublisher.class);
        linkState = mock(EventPortalLinkState.class);
        when(linkState.isConnected()).thenReturn(true);
        Properties build = new Properties();
        build.setProperty("version", "1.9.14-SNAPSHOT");
        meterRegistry = new SimpleMeterRegistry();

        generator = new HeartbeatGenerator(solaceConfiguration, eventPortalProperties,
                solacePublisher, new BuildProperties(build), meterRegistry, linkState);
    }

    @Test
    void heartbeatGaugeFollowsEachPublishResult() {
        when(solacePublisher.publish(any(), anyString())).thenReturn(true, false, true);

        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isEqualTo(1.0);
        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isZero();
        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isEqualTo(1.0);
        assertThat(meterRegistry.find(MAAS_EMA_HEARTBEAT_EVENT_SENT).gauges()).hasSize(1);
    }

    @Test
    void heartbeatGaugeIsZeroWhileTheLinkIsDown() {
        when(solacePublisher.publish(any(), anyString())).thenReturn(true);
        when(linkState.isConnected()).thenReturn(true, false, true);

        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isEqualTo(1.0);
        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isZero();
        generator.sendHeartbeat();
        assertThat(heartbeatGauge()).isEqualTo(1.0);
    }

    private double heartbeatGauge() {
        return meterRegistry.get(MAAS_EMA_HEARTBEAT_EVENT_SENT).gauge().value();
    }
}
