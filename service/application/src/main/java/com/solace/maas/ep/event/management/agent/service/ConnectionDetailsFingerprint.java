package com.solace.maas.ep.event.management.agent.service;

import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.AuthenticationDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.AuthenticationOperationDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.ConnectionDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.CredentialDetailsEvent;
import com.solace.maas.ep.event.management.agent.plugin.messagingService.event.EventProperty;

import java.net.URI;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Collection;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;
import java.util.stream.Collectors;

/**
 * Builds a fingerprint of the connection details that a messaging service client is built from, so a cached
 * client can be reused only while those details are unchanged.
 * <p>
 * Entity IDs are deliberately left out: every upsert of a dynamic resource configuration regenerates them, even
 * when the connection details themselves are identical. The fingerprint is a SHA-256 hash, so credentials are not
 * kept in plain text alongside the cache.
 */
final class ConnectionDetailsFingerprint {

    private ConnectionDetailsFingerprint() {
    }

    static String compute(ConnectionDetailsEvent connectionDetails) {
        StringBuilder canonical = new StringBuilder()
                .append("url=").append(connectionDetails.getUrl())
                .append("|skipTlsVerify=").append(connectionDetails.getSkipTlsVerify())
                .append("|properties=").append(properties(connectionDetails.getProperties()));

        for (AuthenticationDetailsEvent authentication : nullToEmpty(connectionDetails.getAuthenticationDetails())) {
            canonical.append("|auth[protocol=").append(authentication.getProtocol())
                    .append(",properties=").append(properties(authentication.getProperties()));
            for (CredentialDetailsEvent credential : nullToEmpty(authentication.getCredentials())) {
                canonical.append(",credential[source=").append(credential.getSource())
                        .append(",operations=").append(nullToEmpty(credential.getOperations()).stream()
                                .map(AuthenticationOperationDetailsEvent::getName)
                                .sorted()
                                .collect(Collectors.joining(",")))
                        .append(",properties=").append(properties(credential.getProperties()))
                        .append(']');
            }
            canonical.append(']');
        }
        return sha256(canonical.toString());
    }

    /**
     * Returns the URL with any user info (e.g. {@code user:password@}) removed, so it is safe to log.
     */
    static String redactUrl(String url) {
        if (url == null) {
            return null;
        }
        try {
            URI uri = new URI(url);
            if (uri.getUserInfo() == null) {
                return url;
            }
            return new URI(uri.getScheme(), null, uri.getHost(), uri.getPort(), uri.getPath(), uri.getQuery(),
                    uri.getFragment()).toString();
        } catch (URISyntaxException e) {
            // Not a URI (e.g. a Kafka bootstrap server list); these never carry credentials.
            return url;
        }
    }

    private static String properties(Collection<? extends EventProperty> properties) {
        return nullToEmpty(properties).stream()
                .filter(Objects::nonNull)
                .map(property -> property.getName() + "=" + property.getValue())
                .sorted()
                .collect(Collectors.joining(",", "{", "}"));
    }

    private static <E> Collection<E> nullToEmpty(Collection<E> collection) {
        return collection == null ? List.of() : collection;
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 is not available", e);
        }
    }
}
