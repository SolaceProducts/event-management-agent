package com.solace.maas.ep.event.management.agent.config;

import com.solace.maas.ep.event.management.agent.plugin.config.VMRProperties;
import com.solace.maas.ep.event.management.agent.plugin.jacoco.ExcludeFromJacocoGeneratedReport;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.Properties;

@Slf4j
@Configuration
@ConditionalOnProperty(name = "event-portal.gateway.messaging.standalone", havingValue = "false")
@ExcludeFromJacocoGeneratedReport
public class VMRConfiguration {

    @Bean
    public Properties vmrConfig(VMRProperties vmrProperties) {
        return vmrProperties.getVmrProperties();
    }
}
