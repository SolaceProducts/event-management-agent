package com.solace.maas.ep.event.management.agent.health;

import com.solace.maas.ep.event.management.agent.plugin.jacoco.ExcludeFromJacocoGeneratedReport;
import com.solace.messaging.MessagingService;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.health.autoconfigure.contributor.ConditionalOnEnabledHealthIndicator;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;

@ExcludeFromJacocoGeneratedReport
@Configuration
@Profile("!TEST")
@ConditionalOnProperty(name = "event-portal.gateway.messaging.standalone", havingValue = "false")
public class EventPortalLinkHealthConfig {

    @Bean
    public EventPortalLinkState eventPortalLinkState(MessagingService messagingService, MeterRegistry meterRegistry) {
        return new EventPortalLinkState(messagingService, meterRegistry);
    }

    @Bean
    @ConditionalOnEnabledHealthIndicator("evmr")
    public EventPortalLinkHealthIndicator evmrHealthIndicator(EventPortalLinkState eventPortalLinkState) {
        return new EventPortalLinkHealthIndicator(eventPortalLinkState);
    }
}
