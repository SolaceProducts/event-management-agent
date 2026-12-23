package com.solace.maas.ep.event.management.agent.health;

import org.springframework.boot.health.contributor.AbstractHealthIndicator;
import org.springframework.boot.health.contributor.Health;

public class EventPortalLinkHealthIndicator extends AbstractHealthIndicator {

    private final EventPortalLinkState linkState;

    public EventPortalLinkHealthIndicator(EventPortalLinkState linkState) {
        super("Event Portal link health check failed");
        this.linkState = linkState;
    }

    @Override
    protected void doHealthCheck(Health.Builder builder) {
        if (linkState.isConnected()) {
            builder.up();
        } else {
            builder.down();
        }
    }
}
