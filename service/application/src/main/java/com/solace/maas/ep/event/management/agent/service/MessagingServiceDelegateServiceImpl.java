package com.solace.maas.ep.event.management.agent.service;

import com.solace.maas.ep.event.management.agent.config.MessagingServicePluginProperties;
import com.solace.maas.ep.event.management.agent.config.eventPortal.EventPortalProperties;
import com.solace.maas.ep.event.management.agent.event.MessagingServiceEvent;
import com.solace.maas.ep.event.management.agent.plugin.config.MessagingServiceTypeConfig;
import com.solace.maas.ep.event.management.agent.plugin.manager.client.MessagingServiceClientManager;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.ConnectionDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.service.MessagingServiceDelegateService;
import com.solace.maas.ep.event.management.agent.repository.messagingservice.MessagingServiceRepository;
import com.solace.maas.ep.event.management.agent.repository.messagingservice.ServiceAssociationsRepository;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.MessagingServiceEntity;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ServiceAssociationsCompositeKey;
import com.solace.maas.ep.event.management.agent.repository.model.mesagingservice.ServiceAssociationsEntity;
import jakarta.transaction.Transactional;
import lombok.extern.slf4j.Slf4j;
import org.apache.commons.collections4.CollectionUtils;
import org.apache.commons.lang3.ObjectUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Collectors;

import static java.util.stream.Collectors.toCollection;

/**
 * Manages the creation and retrieval of Messaging Service information.
 */
@Slf4j
@Service
public class MessagingServiceDelegateServiceImpl implements MessagingServiceDelegateService {
    private final MessagingServiceRepository repository;
    private final ServiceAssociationsRepository serviceAssociationsRepository;
    private final MessagingServiceEntityToEventConverter entityToEventConverter;
    private final MessagingServiceEventToEntityConverter eventToEntityConverter;
    private final Map<String, CachedClient> messagingServiceClients;
    private final EventPortalProperties eventPortalProperties;


    @Autowired
    public MessagingServiceDelegateServiceImpl(MessagingServiceRepository repository,
                                               MessagingServiceEntityToEventConverter entityToEventConverter,
                                               MessagingServiceEventToEntityConverter eventToEntityConverter,
                                               ServiceAssociationsRepository serviceAssociationsRepository,
                                               EventPortalProperties eventPortalProperties) {
        this.repository = repository;
        this.entityToEventConverter = entityToEventConverter;
        this.eventToEntityConverter = eventToEntityConverter;
        this.serviceAssociationsRepository = serviceAssociationsRepository;
        messagingServiceClients = new ConcurrentHashMap<>();
        this.eventPortalProperties = eventPortalProperties;
    }

    /**
     * Adds a Messaging Service. Right now the only information we're storing is the Connection Details for
     * a Messaging Service. Later on there will be more information.
     *
     * @param messagingServiceEvent Messaging Service Details for a Messaging Service.
     */
    @Transactional
    public MessagingServiceEntity addMessagingService(MessagingServiceEvent messagingServiceEvent) {
        MessagingServiceEntity messagingServiceEntity = eventToEntityConverter.convert(messagingServiceEvent);

        return repository.save(messagingServiceEntity);
    }

    @Transactional
    public Iterable<MessagingServiceEntity> addMessagingServices(List<MessagingServiceEvent> messagingServiceEvents) {
        List<MessagingServiceEntity> messagingServiceEntities = messagingServiceEvents.stream()
                .map(eventToEntityConverter::convert)
                .collect(Collectors.toUnmodifiableList());

        return repository.saveAll(messagingServiceEntities);
    }


    @Transactional
    public Iterable<MessagingServiceEntity> upsertMessagingServiceEvents(List<MessagingServiceEvent> messagingServiceEvents) {
        if (CollectionUtils.isEmpty(messagingServiceEvents)) {
            return List.of();
        }
        List<MessagingServiceEntity> messagingServiceEntities = messagingServiceEvents.stream()
                .map(toBeUpserted -> {
                    MessagingServiceEntity updated = eventToEntityConverter.convert(toBeUpserted);
                    // Lock the broker row so concurrent same-broker upserts don't both orphan-remove the same
                    // cascaded child row, which would fail the second commit with an optimistic-lock error.
                    Optional<MessagingServiceEntity> existing = repository.findAndLockById(toBeUpserted.getId());
                    if (existing.isPresent()) {
                        MessagingServiceEntity existingEntity = existing.get();
                        updated.setScanEntities(existingEntity.getScanEntities());
                    }
                    return updated;

                }).collect(toCollection(ArrayList::new));
        return repository.saveAll(messagingServiceEntities);
    }

    /**
     * Retrieves a specific Messaging Service by ID.
     *
     * @param messagingServiceId The Messaging Service ID.
     * @return The retrieved Messaging Service.
     */
    @SuppressWarnings("unchecked")
    @Override
    @Transactional
    public MessagingServiceEntity getMessagingServiceById(String messagingServiceId) {
        Optional<MessagingServiceEntity> messagingServiceEntityOpt = repository.findById(messagingServiceId);
        return messagingServiceEntityOpt.orElseThrow(() -> {
            String message = String.format("Could not find messaging service with id [%s].", messagingServiceId);
            log.error(message);
            return new NoSuchElementException(message);
        });
    }

    /**
     * Retrieves a Client Connection for a specific Messaging Service. This will use the stored Connection Details
     * to create the Client Connection.
     * <p>
     * Clients are cached per Messaging Service, but only for as long as the stored Connection Details stay the same.
     * In cloud-managed mode every scan or config push command carries the latest connection details (URL,
     * credentials, message VPN) and upserts them before this is called, so a cached client built from older details
     * must be replaced rather than reused (DATAGO-166635).
     *
     * @param messagingServiceId The Messaging Service ID.
     * @param <T>                The Type of the Connection Client being created.
     * @return The created Connection Client.
     */
    @Override
    @SuppressWarnings("unchecked")
    @Transactional
    public <T> T getMessagingServiceClient(String messagingServiceId) {
        log.trace("Retrieving connection details for messaging service {}.", messagingServiceId);

        MessagingServiceEntity messagingServiceEntity = getMessagingServiceById(messagingServiceId);

        // Attempt to retrieve the Messaging Service Manager for this type of Messaging Service. If it is found,
        // we will attempt to create (or reuse) a Connection Client.
        MessagingServiceClientManager<?> clientManager =
                MessagingServiceTypeConfig.getMessagingServiceManagers().get(messagingServiceEntity.getType());
        if (clientManager == null) {
            String message = String.format("Could not retrieve or create the messaging service client for [%s].", messagingServiceId);
            log.error(message);
            throw new RuntimeException(message);
        }

        MessagingServiceEvent messagingServiceEvent = entityToEventConverter.convert(messagingServiceEntity);
        ConnectionDetailsEvent connectionDetailsEvent = messagingServiceEvent.getConnectionDetails().stream()
                .findFirst()
                .orElseThrow(() -> {
                    String message = String.format("Could not find connection details for [%s] messaging service with name: [%s], id: [%s].",
                            messagingServiceEntity.getType(),
                            messagingServiceEntity.getName(),
                            messagingServiceId);
                    log.error(message);
                    return new NoSuchElementException(message);
                });
        connectionDetailsEvent.setSkipTlsVerify(eventPortalProperties.getSkipTlsVerify());

        String fingerprint = ConnectionDetailsFingerprint.compute(connectionDetailsEvent);
        CachedClient cachedClient = messagingServiceClients.compute(messagingServiceId, (id, existing) -> {
            if (existing != null && existing.fingerprint().equals(fingerprint)) {
                return existing;
            }
            if (existing != null) {
                // The previous client is not closed: another scan may still be using it. Solace SEMP clients
                // hold no resources that need closing.
                log.info("Connection details for messaging service [{}] changed. Replacing the cached client. "
                                + "Previous URL: [{}], new URL: [{}].",
                        id, existing.url(), ConnectionDetailsFingerprint.redactUrl(connectionDetailsEvent.getUrl()));
            }
            return new CachedClient(clientManager.getClient(connectionDetailsEvent), fingerprint,
                    ConnectionDetailsFingerprint.redactUrl(connectionDetailsEvent.getUrl()));
        });
        return (T) cachedClient.client();
    }

    /**
     * A cached client and the connection details it was built from.
     *
     * @param client      The client.
     * @param fingerprint {@link ConnectionDetailsFingerprint} of the connection details used to build the client.
     * @param url         The connection URL used to build the client, safe to log.
     */
    private record CachedClient(Object client, String fingerprint, String url) {
    }

    @Transactional
    public void addMessagingServicesRelations(List<MessagingServicePluginProperties> messagingServices) {
        List<ServiceAssociationsEntity> serviceAssociationsEntityList = new ArrayList<>();
        for (MessagingServicePluginProperties messagingService : messagingServices) {
            if (!ObjectUtils.isEmpty(messagingService.getRelatedServices())) {
                messagingService.getRelatedServices().forEach(relatedService ->
                        serviceAssociationsEntityList.add(
                                ServiceAssociationsEntity.builder()
                                        .serviceAssociationsId(ServiceAssociationsCompositeKey.builder()
                                                .parent(getMessagingServiceById(messagingService.getId()))
                                                .child(getMessagingServiceById(relatedService))
                                                .build())
                                        .build()));
            }
        }
        serviceAssociationsRepository.saveAll(serviceAssociationsEntityList);
    }

    public Set<MessagingServiceEntity> getMessagingServicesRelations(String messagingServiceId) {
        Set<MessagingServiceEntity> messagingServiceEntitySet = new HashSet<>();

        List<ServiceAssociationsEntity> serviceAssociationsEntityListParent =
                serviceAssociationsRepository.findByServiceAssociationsId_Parent_Id(messagingServiceId);
        serviceAssociationsEntityListParent.forEach(serviceAssociationsEntity ->
                messagingServiceEntitySet.add(serviceAssociationsEntity.getServiceAssociationsId().getChild()));

        List<ServiceAssociationsEntity> serviceAssociationsEntityListChild =
                serviceAssociationsRepository.findByServiceAssociationsId_Child_Id(messagingServiceId);
        serviceAssociationsEntityListChild.forEach(serviceAssociationsEntity ->
                messagingServiceEntitySet.add(serviceAssociationsEntity.getServiceAssociationsId().getParent()));

        return messagingServiceEntitySet;
    }
}
