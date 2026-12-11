package com.solace.maas.ep.event.management.agent.subscriber.messageProcessors;

import com.solace.maas.ep.common.messages.ScanCommandMessage;
import com.solace.maas.ep.common.model.EventBrokerResourceConfiguration;
import com.solace.maas.ep.common.model.ResourceConfigurationType;
import com.solace.maas.ep.common.model.ScanDestination;
import com.solace.maas.ep.common.model.ScanType;
import com.solace.maas.ep.event.management.agent.TestConfig;
import com.solace.maas.ep.event.management.agent.plugin.service.MessagingServiceDelegateService;
import com.solace.maas.ep.event.management.agent.repository.messagingservice.MessagingServiceRepository;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.MessagingServiceEntity;
import com.solace.maas.ep.event.management.agent.service.MessagingServiceDelegateServiceImpl;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.TestPropertySource;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.reset;
import static org.mockito.Mockito.when;

/**
 * Reproduces DATAGO-166635 / DATAGO-131831 end to end through the real Camel scan routes:
 * two scan commands for the same broker, where the second carries a different SEMP URL
 * (as when mission control starts returning a custom hostname or a corrected port).
 * The second scan must contact the new URL.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, classes = TestConfig.class)
@TestPropertySource(properties = {"event-portal.gateway.messaging.standalone=false", "event-portal.managed=false"})
@ActiveProfiles("TEST")
class ScanCommandStaleSempClientTests {

    private static final String EMPTY_SEMP_LIST = "{\"data\":[],\"meta\":{\"responseCode\":200}}";

    @Autowired
    private ScanCommandMessageProcessor scanCommandMessageProcessor;

    // @Primary mock from MessagingServiceTestConfig; forwarded to the real H2-backed repository below
    // so the scan records saved by the real routes can reference a persisted broker row.
    @Autowired
    private MessagingServiceRepository repository;

    @Autowired
    @Qualifier("messagingServiceRepository")
    private MessagingServiceRepository jpaRepository;

    // @Primary mock from TestConfig, injected into the Solace scan processors.
    @Autowired
    private MessagingServiceDelegateService delegateServiceMock;

    // The real bean, which holds the SEMP client cache under test.
    @Autowired
    private MessagingServiceDelegateServiceImpl delegateService;

    private final List<HttpServer> servers = new ArrayList<>();

    @BeforeEach
    @SuppressWarnings("unchecked")
    void setUp() {
        reset(repository, delegateServiceMock);

        when(repository.saveAll(any()))
                .thenAnswer(inv -> jpaRepository.saveAll((Iterable<MessagingServiceEntity>) inv.getArgument(0)));
        when(repository.findById(anyString())).thenAnswer(inv -> jpaRepository.findById(inv.getArgument(0)));
        when(repository.findAndLockById(anyString()))
                .thenAnswer(inv -> jpaRepository.findAndLockById(inv.getArgument(0)));

        when(delegateServiceMock.getMessagingServiceClient(anyString()))
                .thenAnswer(inv -> delegateService.getMessagingServiceClient(inv.getArgument(0)));
        when(delegateServiceMock.getMessagingServiceById(anyString()))
                .thenAnswer(inv -> delegateService.getMessagingServiceById(inv.getArgument(0)));
    }

    @AfterEach
    void tearDown() {
        servers.forEach(server -> server.stop(0));
        reset(repository, delegateServiceMock);
    }

    @Test
    void secondScanUsesNewSempUrlFromScanCommand() throws IOException {
        // Unique per test: the cache under test lives in a Spring bean shared across the test context.
        String messagingServiceId = "svc-" + UUID.randomUUID();
        AtomicInteger hitsOnOldUrl = new AtomicInteger();
        AtomicInteger hitsOnNewUrl = new AtomicInteger();
        String oldUrl = startFakeSemp(hitsOnOldUrl);
        String newUrl = startFakeSemp(hitsOnNewUrl);

        scanCommandMessageProcessor.processMessage(scanCommand(messagingServiceId, oldUrl));
        await().atMost(Duration.ofSeconds(20)).until(() -> hitsOnOldUrl.get() > 0);
        int oldHitsAfterFirstScan = hitsOnOldUrl.get();

        scanCommandMessageProcessor.processMessage(scanCommand(messagingServiceId, newUrl));

        // Wait until the second scan has contacted *some* SEMP server, then check which one.
        await().atMost(Duration.ofSeconds(20))
                .until(() -> hitsOnNewUrl.get() + hitsOnOldUrl.get() > oldHitsAfterFirstScan);
        assertThat(hitsOnOldUrl.get())
                .as("SEMP requests to the first scan's URL after the second scan command changed it")
                .isEqualTo(oldHitsAfterFirstScan);
        assertThat(hitsOnNewUrl.get())
                .as("SEMP requests to the URL in the second scan command")
                .isPositive();
    }

    private String startFakeSemp(AtomicInteger hits) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/", exchange -> {
            hits.incrementAndGet();
            byte[] body = EMPTY_SEMP_LIST.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            try (OutputStream out = exchange.getResponseBody()) {
                out.write(body);
            }
        });
        server.start();
        servers.add(server);
        return "http://localhost:" + server.getAddress().getPort();
    }

    private static ScanCommandMessage scanCommand(String messagingServiceId, String sempUrl) {
        EventBrokerResourceConfiguration resource =
                EventBrokerResourceConfigTestHelper.buildResourceConfiguration(ResourceConfigurationType.SOLACE);
        resource.setId(messagingServiceId);
        resource.getConnections().get(0).setUrl(sempUrl);

        ScanCommandMessage msg = new ScanCommandMessage(
                messagingServiceId,
                "scan-" + UUID.randomUUID(),
                List.of(ScanType.SOLACE_QUEUE_LISTING),
                List.of(ScanDestination.EVENT_PORTAL),
                List.of(resource));
        msg.setOrgId("orgId");
        msg.setOriginOrgId("orgId");
        msg.setTraceId("traceId");
        msg.setActorId("actorId");
        return msg;
    }
}
