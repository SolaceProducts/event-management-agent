package com.solace.maas.ep.event.management.agent.logging;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.LoggerContext;
import ch.qos.logback.classic.spi.LoggingEvent;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import net.logstash.logback.encoder.LogstashEncoder;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;

import java.nio.charset.StandardCharsets;

import static com.solace.maas.ep.event.management.agent.logging.LogEvents.EVMR_DISCONNECTED;
import static org.assertj.core.api.Assertions.assertThat;

class LogEventsTest {

    @Test
    void namedEventIsWrittenAsAJsonField() throws Exception {
        LoggerContext context = (LoggerContext) LoggerFactory.getILoggerFactory();
        LogstashEncoder encoder = new LogstashEncoder();
        encoder.setContext(context);
        encoder.setCustomFields("{\"component\":\"event-portal\"}");
        encoder.start();
        Logger logger = context.getLogger("test");
        LoggingEvent event = new LoggingEvent(Logger.FQCN, logger, Level.WARN, "Lost the connection", null, null);
        event.addMarker(EVMR_DISCONNECTED);

        JsonNode json = new ObjectMapper().readTree(new String(encoder.encode(event), StandardCharsets.UTF_8));

        assertThat(json.get("event").asText()).isEqualTo("evmr_disconnected");
        assertThat(json.get("level").asText()).isEqualTo("WARN");
        assertThat(json.get("logger_name").asText()).isEqualTo("test");
        assertThat(json.get("message").asText()).isEqualTo("Lost the connection");
        assertThat(json.get("component").asText()).isEqualTo("event-portal");
    }
}
