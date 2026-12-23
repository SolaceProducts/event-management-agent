package com.solace.maas.ep.event.management.agent.logging;

import net.logstash.logback.marker.LogstashMarker;
import net.logstash.logback.marker.Markers;

public final class LogEvents {

    public static final String EVENT_FIELD = "event";

    public static final LogstashMarker EVMR_CONNECTED = event("evmr_connected");
    public static final LogstashMarker EVMR_DISCONNECTED = event("evmr_disconnected");
    public static final LogstashMarker EVMR_RECONNECTED = event("evmr_reconnected");
    public static final LogstashMarker EVMR_CONNECTION_ENDED = event("evmr_connection_ended");
    public static final LogstashMarker SCAN_FAILED = event("scan_failed");
    public static final LogstashMarker CONFIG_PUSH_FAILED = event("config_push_failed");

    private LogEvents() {
    }

    private static LogstashMarker event(String name) {
        return Markers.append(EVENT_FIELD, name);
    }
}
