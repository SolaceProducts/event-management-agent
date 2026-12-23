package com.solace.maas.ep.event.management.agent.micrometer;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.web.server.LocalManagementPort;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Profile;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.ActiveProfiles;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Collection;

import static com.solace.maas.ep.common.metrics.ObservabilityConstants.MAAS_EMA_SCAN_EVENT_SENT;
import static com.solace.maas.ep.common.metrics.ObservabilityConstants.ORG_ID_TAG;
import static com.solace.maas.ep.common.metrics.ObservabilityConstants.SCAN_ID_TAG;
import static com.solace.maas.ep.common.metrics.ObservabilityConstants.STATUS_TAG;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.annotation.DirtiesContext.ClassMode.AFTER_CLASS;

@ActiveProfiles({"TEST", "prometheus-test"})
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "spring.config.additional-location=classpath:/ema-fips-defaults.yml",
        "management.server.port=0",
        "management.metrics.enable.all=true"
})
@DirtiesContext(classMode = AFTER_CLASS)
class MicrometerPrometheusConfigTest {

    private final HttpClient httpClient = HttpClient.newHttpClient();

    @LocalManagementPort
    private int managementPort;

    @LocalServerPort
    private int serverPort;

    @Autowired
    private MeterRegistry meterRegistry;

    @Autowired
    private PrometheusMeterRegistry prometheusMeterRegistry;

    @Test
    void scanIdTagIsNotExportedToPrometheus() {
        meterRegistry.counter(MAAS_EMA_SCAN_EVENT_SENT, STATUS_TAG, "COMPLETE", SCAN_ID_TAG, "scan-1", ORG_ID_TAG, "org-1").increment();
        meterRegistry.counter(MAAS_EMA_SCAN_EVENT_SENT, STATUS_TAG, "COMPLETE", SCAN_ID_TAG, "scan-2", ORG_ID_TAG, "org-1").increment();

        Collection<Counter> counters = prometheusMeterRegistry.find(MAAS_EMA_SCAN_EVENT_SENT).tag(ORG_ID_TAG, "org-1").counters();

        assertThat(counters).hasSize(1);
        Counter counter = counters.iterator().next();
        assertThat(counter.count()).isEqualTo(2.0);
        assertThat(counter.getId().getTag(SCAN_ID_TAG)).isNull();
    }

    @Test
    void prometheusEndpointIsServedOnManagementPort() throws Exception {
        meterRegistry.counter(MAAS_EMA_SCAN_EVENT_SENT, STATUS_TAG, "FAILED", SCAN_ID_TAG, "scan-3", ORG_ID_TAG, "org-2").increment();

        HttpResponse<String> response = get(managementPort, "/actuator/prometheus");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body())
                .contains("maas_ema_scan_event_sent_total{")
                .contains("org_id=\"org-2\"")
                .doesNotContain("scan_id=");
    }

    @Test
    void healthIsServedOnManagementPortOnly() throws Exception {
        assertThat(get(managementPort, "/actuator/health").statusCode()).isEqualTo(200);
        assertThat(get(serverPort, "/actuator/health").statusCode()).isEqualTo(404);
    }

    @TestConfiguration
    @Profile("prometheus-test")
    static class PermitAllSecurityConfig {
        @Bean
        SecurityFilterChain permitAllSecurityFilterChain(HttpSecurity http) throws Exception {
            return http.authorizeHttpRequests(auth -> auth.anyRequest().permitAll()).build();
        }
    }

    private HttpResponse<String> get(int port, String path) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).GET().build();
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
