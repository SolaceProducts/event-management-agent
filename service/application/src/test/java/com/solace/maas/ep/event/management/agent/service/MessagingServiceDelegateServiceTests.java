package com.solace.maas.ep.event.management.agent.service;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.solace.maas.ep.event.management.agent.TestConfig;
import com.solace.maas.ep.event.management.agent.config.MessagingServicePluginProperties;
import com.solace.maas.ep.event.management.agent.config.eventPortal.EventPortalProperties;
import com.solace.maas.ep.event.management.agent.config.plugin.enumeration.MessagingServiceType;
import com.solace.maas.ep.event.management.agent.event.MessagingServiceEvent;
import com.solace.maas.ep.event.management.agent.plugin.config.MessagingServiceTypeConfig;
import com.solace.maas.ep.event.management.agent.plugin.manager.client.MessagingServiceClientManager;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.AuthenticationDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.AuthenticationOperationDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.ConnectionDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.CredentialDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.EventProperty;
import com.solace.maas.ep.event.management.agent.repository.messagingservice.MessagingServiceRepository;
import com.solace.maas.ep.event.management.agent.repository.messagingservice.ServiceAssociationsRepository;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.AuthenticationDetailsEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ConnectionDetailsEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ConnectionPropertiesEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.CredentialDetailsEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.CredentialOperationsEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.CredentialPropertiesEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.MessagingServiceEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ServiceAssociationsCompositeKey;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ServiceAssociationsEntity;
import net.logstash.logback.encoder.org.apache.commons.lang3.ArrayUtils;
import org.apache.kafka.clients.admin.AdminClient;
import com.solace.maas.ep.event.management.agent.plugin.solace.manager.client.SolaceSempClientManagerImpl;
import com.solace.maas.ep.event.management.agent.plugin.solace.processor.semp.SolaceHttpSemp;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mock;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import java.time.Duration;
import java.util.List;
import java.util.NoSuchElementException;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatNoException;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.after;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.timeout;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ActiveProfiles("TEST")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, classes = TestConfig.class)
@SuppressWarnings("PMD")
public class MessagingServiceDelegateServiceTests {
    @Autowired
    private MessagingServiceEventToEntityConverter eventToEntityConverter;
    @Autowired
    private MessagingServiceEntityToEventConverter entityToEventConverter;
    @Mock
    private MessagingServiceRepository repository;
    @Mock
    private ServiceAssociationsRepository serviceAssociationsRepository;
    @Mock
    private EventPortalProperties eventPortalProperties;

    private MessagingServiceDelegateServiceImpl messagingServiceDelegateService;

    @BeforeEach
    public void setUp() {
        messagingServiceDelegateService =
                new MessagingServiceDelegateServiceImpl(repository, entityToEventConverter, eventToEntityConverter,
                        serviceAssociationsRepository, eventPortalProperties);
    }

    @Test
    public void testAddMessagingService() {
        AuthenticationDetailsEvent authenticationDetailsEvent = AuthenticationDetailsEvent.builder()
                .id(UUID.randomUUID().toString())
                .protocol("SEMP")
                .credentials(List.of(CredentialDetailsEvent.builder()
                        .operations(List.of(AuthenticationOperationDetailsEvent.builder()
                                .name("ALL")
                                .build()))
                        .properties(List.of(
                                EventProperty.builder()
                                        .name("username")
                                        .value("username")
                                        .build(),
                                EventProperty.builder()
                                        .name("password")
                                        .value("password")
                                        .build()))
                        .build()))
                .build();

        ConnectionDetailsEvent connectionDetailsEvent = ConnectionDetailsEvent.builder()
                .name("connectionDetails")
                .url("localhost:9090")
                .authenticationDetails(List.of(authenticationDetailsEvent))
                .build();

        MessagingServiceEvent messagingServiceEvent = MessagingServiceEvent.builder()
                .messagingServiceType(MessagingServiceType.SOLACE.name())
                .name("service1")
                .connectionDetails(List.of(connectionDetailsEvent))
                .build();

        MessagingServiceEntity messagingServiceEntity = eventToEntityConverter.convert(messagingServiceEvent);
        when(repository.save(any(MessagingServiceEntity.class)))
                .thenReturn(messagingServiceEntity);

        messagingServiceDelegateService.addMessagingService(messagingServiceEvent);

        assertThatNoException();
    }

    @Test
    void testUpsertMessagingServiceEventsAcquiresPessimisticLock() {
        MessagingServiceEvent messagingServiceEvent = MessagingServiceEvent.builder()
                .id("testService")
                .messagingServiceType(MessagingServiceType.SOLACE.name())
                .name("service1")
                .connectionDetails(List.of())
                .build();

        MessagingServiceEntity existingEntity = MessagingServiceEntity.builder()
                .id("testService")
                .name("service1")
                .type(MessagingServiceType.SOLACE.name())
                .build();

        when(repository.findAndLockById("testService"))
                .thenReturn(Optional.of(existingEntity));
        when(repository.saveAll(any()))
                .thenReturn(List.of(existingEntity));

        messagingServiceDelegateService.upsertMessagingServiceEvents(List.of(messagingServiceEvent));

        verify(repository, times(1)).findAndLockById("testService");
        verify(repository, never()).findById(any(String.class));
        verify(repository, times(1)).saveAll(any());
    }

    @Test
    public void testGetMessagingServiceClient() {
        MessagingServiceClientManager clientManager = mock(MessagingServiceClientManager.class);

        MessagingServiceTypeConfig.getMessagingServiceManagers().put("KAFKA", clientManager);

        byte[] encryptedPassword = "encryptedPassword".getBytes();

        MessagingServiceEntity messagingServiceEntity = MessagingServiceEntity.builder()
                .name("service1")
                .id("testService")
                .type(MessagingServiceType.KAFKA.name())
                .build();

        ConnectionDetailsEntity connectionDetailsEntity = ConnectionDetailsEntity.builder()
                .messagingService(messagingServiceEntity)
                .name("connectionDetails")
                .url("localhost:9090")
                .build();
        messagingServiceEntity.setConnections(List.of(connectionDetailsEntity));

        AuthenticationDetailsEntity authenticationDetailsEntity = AuthenticationDetailsEntity.builder()
                .id(UUID.randomUUID().toString())
                .connections(connectionDetailsEntity)
                .protocol("PLAINTEXT")
                .build();
        connectionDetailsEntity.setAuthentication(List.of(authenticationDetailsEntity));

        CredentialDetailsEntity credentialDetailsEntity = CredentialDetailsEntity.builder()
                .authentication(authenticationDetailsEntity)
                .properties(List.of(
                        CredentialPropertiesEntity.builder()
                                .name("username")
                                .value("username")
                                .build(),
                        CredentialPropertiesEntity.builder()
                                .name("password")
                                .value(ArrayUtils.toString(encryptedPassword))
                                .build()))
                .build();
        authenticationDetailsEntity.setCredentials(List.of(credentialDetailsEntity));

        CredentialOperationsEntity credentialOperationsEntity = CredentialOperationsEntity.builder()
                .credentials(credentialDetailsEntity)
                .name("ALL")
                .build();
        credentialDetailsEntity.setOperations(List.of(credentialOperationsEntity));

        when(repository.findById(any(String.class)))
                .thenReturn(Optional.of(messagingServiceEntity));

        when(clientManager.getClient(any(ConnectionDetailsEvent.class)))
                .thenReturn(mock(AdminClient.class));

        AdminClient result = messagingServiceDelegateService.getMessagingServiceClient("testService");

        result.close();

        assertThat(result).isNotNull();
    }

    // ---- Stale SEMP client cache (DATAGO-166635 / DATAGO-131831) ----

    private static final String SOLACE = MessagingServiceType.SOLACE.name();
    private static final String STALE_SVC_ID = "staleCacheService";

    private MessagingServiceClientManager<?> originalSolaceManager;

    @BeforeEach
    void saveSolaceManager() {
        originalSolaceManager = MessagingServiceTypeConfig.getMessagingServiceManagers().get(SOLACE);
    }

    @AfterEach
    void restoreSolaceManager() {
        if (originalSolaceManager == null) {
            MessagingServiceTypeConfig.getMessagingServiceManagers().remove(SOLACE);
        } else {
            MessagingServiceTypeConfig.getMessagingServiceManagers().put(SOLACE, originalSolaceManager);
        }
    }

    private MessagingServiceEntity solaceEntity(String url, String username, String password, String msgVpn) {
        MessagingServiceEntity messagingServiceEntity = MessagingServiceEntity.builder()
                .id(STALE_SVC_ID)
                .name("prod-broker")
                .type(SOLACE)
                .build();

        ConnectionDetailsEntity connectionDetailsEntity = ConnectionDetailsEntity.builder()
                .messagingService(messagingServiceEntity)
                .name("semp")
                .url(url)
                .build();
        connectionDetailsEntity.setProperties(List.of(ConnectionPropertiesEntity.builder()
                .name("msgVpn")
                .value(msgVpn)
                .connectionDetails(connectionDetailsEntity)
                .build()));
        messagingServiceEntity.setConnections(List.of(connectionDetailsEntity));

        AuthenticationDetailsEntity authenticationDetailsEntity = AuthenticationDetailsEntity.builder()
                .id(UUID.randomUUID().toString())
                .connections(connectionDetailsEntity)
                .protocol("SEMP")
                .build();
        connectionDetailsEntity.setAuthentication(List.of(authenticationDetailsEntity));

        CredentialDetailsEntity credentialDetailsEntity = CredentialDetailsEntity.builder()
                .authentication(authenticationDetailsEntity)
                .properties(List.of(
                        CredentialPropertiesEntity.builder().name("username").value(username).build(),
                        CredentialPropertiesEntity.builder().name("password").value(password).build()))
                .build();
        authenticationDetailsEntity.setCredentials(List.of(credentialDetailsEntity));
        credentialDetailsEntity.setOperations(List.of(CredentialOperationsEntity.builder()
                .credentials(credentialDetailsEntity)
                .name("ALL")
                .build()));

        return messagingServiceEntity;
    }

    private List<SolaceHttpSemp> clientsForTwoScans(MessagingServiceEntity first, MessagingServiceEntity second) {
        MessagingServiceTypeConfig.getMessagingServiceManagers().put(SOLACE, new SolaceSempClientManagerImpl());
        when(repository.findById(STALE_SVC_ID)).thenReturn(Optional.of(first), Optional.of(second));

        SolaceHttpSemp firstClient = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        SolaceHttpSemp secondClient = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        return List.of(firstClient, secondClient);
    }

    @Test
    void getMessagingServiceClientUsesNewUrlWhenHostChanges() {
        List<SolaceHttpSemp> clients = clientsForTwoScans(
                solaceEntity("https://mr-connection-abc.messaging.solace.cloud:943", "admin", "pw", "vpn"),
                solaceEntity("https://events.custom-domain.example:943", "admin", "pw", "vpn"));

        assertThat(clients.get(0).getSempClient().getConnectionUrl())
                .isEqualTo("https://mr-connection-abc.messaging.solace.cloud:943");
        assertThat(clients.get(1).getSempClient().getConnectionUrl())
                .isEqualTo("https://events.custom-domain.example:943");
    }

    @Test
    void getMessagingServiceClientUsesNewUrlWhenPortChanges() {
        List<SolaceHttpSemp> clients = clientsForTwoScans(
                solaceEntity("https://broker.example:443", "admin", "pw", "vpn"),
                solaceEntity("https://broker.example:943", "admin", "pw", "vpn"));

        assertThat(clients.get(1).getSempClient().getConnectionUrl()).isEqualTo("https://broker.example:943");
    }

    @Test
    void getMessagingServiceClientUsesNewCredentialsWhenTheyChange() {
        List<SolaceHttpSemp> clients = clientsForTwoScans(
                solaceEntity("https://broker.example:943", "admin", "old-pw", "vpn"),
                solaceEntity("https://broker.example:943", "admin2", "new-pw", "vpn"));

        assertThat(clients.get(1).getSempClient().getUsername()).isEqualTo("admin2");
        assertThat(clients.get(1).getSempClient().getPassword()).isEqualTo("new-pw");
    }

    @Test
    void getMessagingServiceClientUsesNewMsgVpnWhenItChanges() {
        List<SolaceHttpSemp> clients = clientsForTwoScans(
                solaceEntity("https://broker.example:943", "admin", "pw", "vpn-a"),
                solaceEntity("https://broker.example:943", "admin", "pw", "vpn-b"));

        assertThat(clients.get(1).getSempClient().getMsgVpn()).isEqualTo("vpn-b");
    }

    @Test
    void getMessagingServiceClientReusesClientWhenConnectionDetailsUnchanged() {
        List<SolaceHttpSemp> clients = clientsForTwoScans(
                solaceEntity("https://broker.example:943", "admin", "pw", "vpn"),
                solaceEntity("https://broker.example:943", "admin", "pw", "vpn"));

        assertThat(clients.get(1)).isSameAs(clients.get(0));
    }

    // ---- Replaced clients: warning for non-Solace types, delayed close of AutoCloseable clients ----

    private ListAppender<ILoggingEvent> captureDelegateLogs() {
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        ((Logger) LoggerFactory.getLogger(MessagingServiceDelegateServiceImpl.class)).addAppender(appender);
        return appender;
    }

    private static void stopCapturing(ListAppender<ILoggingEvent> appender) {
        ((Logger) LoggerFactory.getLogger(MessagingServiceDelegateServiceImpl.class)).detachAppender(appender);
    }

    private static List<String> warnings(ListAppender<ILoggingEvent> appender) {
        return appender.list.stream()
                .filter(event -> event.getLevel() == Level.WARN)
                .map(ILoggingEvent::getFormattedMessage)
                .toList();
    }

    private List<AdminClient> kafkaClientsForUrlChange() {
        MessagingServiceEntity first = solaceEntity("broker-a:9092", "admin", "pw", "vpn");
        first.setType(MessagingServiceType.KAFKA.name());
        MessagingServiceEntity second = solaceEntity("broker-b:9092", "admin", "pw", "vpn");
        second.setType(MessagingServiceType.KAFKA.name());

        AdminClient firstAdmin = mock(AdminClient.class);
        AdminClient secondAdmin = mock(AdminClient.class);
        MessagingServiceClientManager clientManager = mock(MessagingServiceClientManager.class);
        when(clientManager.getClient(any(ConnectionDetailsEvent.class))).thenReturn(firstAdmin, secondAdmin);
        MessagingServiceTypeConfig.getMessagingServiceManagers().put(MessagingServiceType.KAFKA.name(), clientManager);
        when(repository.findById(STALE_SVC_ID)).thenReturn(Optional.of(first), Optional.of(second));

        AdminClient firstResult = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        AdminClient secondResult = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        assertThat(firstResult).isSameAs(firstAdmin);
        assertThat(secondResult).isSameAs(secondAdmin);
        return List.of(firstAdmin, secondAdmin);
    }

    @Test
    void replacedKafkaClientLogsWarningAndIsClosedAfterDelay() {
        messagingServiceDelegateService.setRetiredClientCloseDelay(Duration.ZERO);
        ListAppender<ILoggingEvent> logs = captureDelegateLogs();
        try {
            List<AdminClient> admins = kafkaClientsForUrlChange();

            verify(admins.get(0), timeout(5_000)).close(Duration.ofSeconds(30));
            verify(admins.get(1), never()).close(any(Duration.class));
            assertThat(warnings(logs)).anySatisfy(warning -> assertThat(warning)
                    .contains("Replaced the cached [KAFKA] client for messaging service [" + STALE_SVC_ID + "]"));
        } finally {
            stopCapturing(logs);
        }
    }

    @Test
    void replacedKafkaClientIsNotClosedBeforeDelay() {
        messagingServiceDelegateService.setRetiredClientCloseDelay(Duration.ofHours(1));

        List<AdminClient> admins = kafkaClientsForUrlChange();

        verify(admins.get(0), after(500).never()).close(any(Duration.class));
        verify(admins.get(0), never()).close();
    }

    @Test
    void replacedSolaceClientDoesNotLogWarning() {
        ListAppender<ILoggingEvent> logs = captureDelegateLogs();
        try {
            clientsForTwoScans(
                    solaceEntity("https://broker.example:443", "admin", "pw", "vpn"),
                    solaceEntity("https://broker.example:943", "admin", "pw", "vpn"));

            assertThat(warnings(logs)).isEmpty();
            assertThat(logs.list).anySatisfy(event -> assertThat(event.getFormattedMessage())
                    .contains("Connection details for messaging service [" + STALE_SVC_ID + "] changed"));
        } finally {
            stopCapturing(logs);
        }
    }

    @Test
    void failedClientCreationKeepsAndDoesNotCloseTheCachedClient() {
        messagingServiceDelegateService.setRetiredClientCloseDelay(Duration.ZERO);
        MessagingServiceEntity original = solaceEntity("broker-a:9092", "admin", "pw", "vpn");
        original.setType(MessagingServiceType.KAFKA.name());
        MessagingServiceEntity changed = solaceEntity("broker-b:9092", "admin", "pw", "vpn");
        changed.setType(MessagingServiceType.KAFKA.name());

        AdminClient cachedAdmin = mock(AdminClient.class);
        MessagingServiceClientManager clientManager = mock(MessagingServiceClientManager.class);
        when(clientManager.getClient(any(ConnectionDetailsEvent.class)))
                .thenReturn(cachedAdmin)
                .thenThrow(new IllegalStateException("cannot create client"));
        MessagingServiceTypeConfig.getMessagingServiceManagers().put(MessagingServiceType.KAFKA.name(), clientManager);
        when(repository.findById(STALE_SVC_ID))
                .thenReturn(Optional.of(original), Optional.of(changed), Optional.of(original));

        AdminClient first = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        assertThat(first).isSameAs(cachedAdmin);

        assertThatThrownBy(() -> messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID))
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("cannot create client");

        verify(cachedAdmin, after(500).never()).close(any(Duration.class));
        verify(cachedAdmin, never()).close();

        AdminClient afterFailure = messagingServiceDelegateService.getMessagingServiceClient(STALE_SVC_ID);
        assertThat(afterFailure).isSameAs(cachedAdmin);
        verify(clientManager, times(2)).getClient(any(ConnectionDetailsEvent.class));
    }

    @Test
    void reusingCachedClientLogsDebugMessage() {
        Logger delegateLogger = (Logger) LoggerFactory.getLogger(MessagingServiceDelegateServiceImpl.class);
        Level originalLevel = delegateLogger.getLevel();
        delegateLogger.setLevel(Level.DEBUG);
        ListAppender<ILoggingEvent> logs = captureDelegateLogs();
        try {
            clientsForTwoScans(
                    solaceEntity("https://broker.example:943", "admin", "pw", "vpn"),
                    solaceEntity("https://broker.example:943", "admin", "pw", "vpn"));

            assertThat(logs.list)
                    .filteredOn(event -> event.getLevel() == Level.DEBUG)
                    .extracting(ILoggingEvent::getFormattedMessage)
                    .containsExactly("Reusing the cached client for messaging service [" + STALE_SVC_ID + "].");
        } finally {
            stopCapturing(logs);
            delegateLogger.setLevel(originalLevel);
        }
    }

    @Test
    public void testGetMessagingServiceClientNoConnection() {
        MessagingServiceClientManager clientManager = mock(MessagingServiceClientManager.class);

        MessagingServiceTypeConfig.getMessagingServiceManagers().put("KAFKA", clientManager);

        MessagingServiceEntity messagingServiceEntity = MessagingServiceEntity.builder()
                .name("service1")
                .id("testService")
                .type(MessagingServiceType.KAFKA.name())
                .build();

        when(repository.findById(any(String.class)))
                .thenReturn(Optional.of(messagingServiceEntity));

        when(clientManager.getClient(any(ConnectionDetailsEvent.class)))
                .thenReturn(mock(AdminClient.class));

        String errorMessage = "";
        try {
            AdminClient result = messagingServiceDelegateService.getMessagingServiceClient("testService");
            result.close();
        } catch (NoSuchElementException e) {
            errorMessage = e.getMessage();
        }

        assertThat(errorMessage)
                .isEqualTo("Could not find connection details for [KAFKA] messaging service with name: [service1], id: [testService].");
    }

    @Test
    void testAddMessagingServicesRelations() {
        MessagingServicePluginProperties messagingServicePluginProperties = MessagingServicePluginProperties.builder()
                .id("testService")
                .name("service1")
                .relatedServices(List.of("a", "b"))
                .type(MessagingServiceType.KAFKA.name())
                .build();

        MessagingServiceEntity messagingServiceEntity = MessagingServiceEntity.builder()
                .name("service1")
                .id("testService")
                .type(MessagingServiceType.KAFKA.name())
                .build();

        when(repository.findById(any(String.class)))
                .thenReturn(Optional.of(messagingServiceEntity));

        messagingServiceDelegateService.addMessagingServicesRelations(List.of(messagingServicePluginProperties));

        assertThatNoException();
    }

    @Test
    void testGetMessagingServicesRelations() {

        String serviceId = "serviceId";

        MessagingServiceEntity serviceEntity = MessagingServiceEntity.builder()
                .name("service1")
                .id(serviceId)
                .type(MessagingServiceType.KAFKA.name())
                .build();

        MessagingServiceEntity relatedEntity = MessagingServiceEntity.builder()
                .name("service1" + "related")
                .id(serviceId + "related")
                .type(MessagingServiceType.CONFLUENT_SCHEMA_REGISTRY.name())
                .build();

        ServiceAssociationsEntity parentServiceAssociationsEntity = ServiceAssociationsEntity.builder()
                .serviceAssociationsId(ServiceAssociationsCompositeKey.builder()
                        .parent(serviceEntity)
                        .child(relatedEntity)
                        .build())
                .build();

        ServiceAssociationsEntity childServiceAssociationsEntity = ServiceAssociationsEntity.builder()
                .serviceAssociationsId(ServiceAssociationsCompositeKey.builder()
                        .parent(relatedEntity)
                        .child(serviceEntity)
                        .build())
                .build();

        when(serviceAssociationsRepository.findByServiceAssociationsId_Parent_Id(serviceId))
                .thenReturn(List.of(parentServiceAssociationsEntity));
        when(serviceAssociationsRepository.findByServiceAssociationsId_Child_Id(serviceId))
                .thenReturn(List.of(childServiceAssociationsEntity));

        Set<MessagingServiceEntity> messagingServiceEntitySet = messagingServiceDelegateService.getMessagingServicesRelations(serviceId);

        assertThat(messagingServiceEntitySet).hasSize(1);
        assertThat(messagingServiceEntitySet).contains(relatedEntity);
        assertThatNoException();
    }

}
