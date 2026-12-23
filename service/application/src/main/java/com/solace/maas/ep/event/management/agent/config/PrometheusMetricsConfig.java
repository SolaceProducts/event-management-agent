package com.solace.maas.ep.event.management.agent.config;

import io.micrometer.core.instrument.config.MeterFilter;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import org.springframework.boot.micrometer.metrics.autoconfigure.MeterRegistryCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import static com.solace.maas.ep.common.metrics.ObservabilityConstants.SCAN_ID_TAG;

@Configuration
public class PrometheusMetricsConfig {

    @Bean
    public MeterRegistryCustomizer<PrometheusMeterRegistry> prometheusIgnoreScanIdTag() {
        return registry -> registry.config().meterFilter(MeterFilter.ignoreTags(SCAN_ID_TAG));
    }
}
