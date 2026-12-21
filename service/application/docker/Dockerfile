ARG BASE_IMAGE
# TARGETARCH (amd64 or arm64) comes from BuildKit and picks the OpenTofu and provider builds below and
# the final stage, so one Dockerfile builds every platform in --platform.
FROM ${BASE_IMAGE} AS common
ARG TARGETARCH

# default user name is "emauser"
ARG USER=emauser
ENV HOME /home/$USER

VOLUME /tmp

# DATAGO-156209: the eclipse-temurin Alpine base image lags Alpine security fixes (openssl,
# libexpat, brotli-libs, ...: DATAGO-140112, 158878, 156209), so upgrade all OS packages instead
# of a hand-picked subset. BUILD_TIMESTAMP is unique per CI build; referencing it here stops the
# build cache from replaying an old copy of this layer that predates newer Alpine fixes.
ARG BUILD_TIMESTAMP
RUN echo "apk upgrade at ${BUILD_TIMESTAMP}" && apk --no-cache upgrade

# create user and directory setup
RUN adduser -D $USER && \
    mkdir -p /opt/ema && \
    chmod 777 /opt/ema && \
    mkdir -p /opt/ema/terraform && \
    chmod 777 /opt/ema/terraform && \
    chown -R $USER:$USER $HOME && \
    chown -R $USER:$USER /opt/ema/

WORKDIR /opt/ema

COPY tofu_1.13.10_${TARGETARCH}.apk /opt/ema/terraform
RUN apk --update add --allow-untrusted /opt/ema/terraform/tofu_1.13.10_${TARGETARCH}.apk

COPY .terraformrc $HOME/.terraformrc
RUN printf '#!/bin/ash\ntofu $*' > /opt/ema/terraform/terraform
RUN chmod +x /opt/ema/terraform/terraform
ENV PATH $PATH:/opt/ema/terraform

ARG SOLACE_PROVIDER_VERSION=1.4.3
ADD terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_linux_${TARGETARCH}.zip /opt/ema/terraform

RUN unzip /opt/ema/terraform/terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_linux_${TARGETARCH}.zip -d /opt/ema/terraform && \
    rm /opt/ema/terraform/terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_linux_${TARGETARCH}.zip

ARG GITHASH
ARG GITBRANCH
ARG BUILD_TIMESTAMP

ENV GITHASH="${GITHASH}" \
    GITBRANCH="${GITBRANCH}" \
    BUILD_TIMESTAMP="${BUILD_TIMESTAMP}"

# DATAGO-162526: interim mitigation for CVE-2026-114938 (Java4Shell). Turns off AVX-512 so the JVM can't use the
# vulnerable Base64 decoder. Set in JDK_JAVA_OPTIONS, not JAVA_OPTS, because users and Helm charts set their own
# JAVA_OPTS, which would replace it. Remove once the base image ships Java 25.0.5.1+4 or later.
# amd64 only: UseAVX is an x86 flag, and an arm64 JVM refuses to start on an option it does not recognise.
# arm64 has no AVX-512 decoder to turn off.
FROM common AS arch-amd64
ENV JDK_JAVA_OPTIONS="-XX:UseAVX=2"

FROM common AS arch-arm64

FROM arch-${TARGETARCH}
ARG USER=emauser

# switch to the created user from root
USER $USER

ARG JAR_FILE
ADD ${JAR_FILE} app.jar

ENTRYPOINT [ "sh", "-c", "java $JAVA_OPTS -Djava.security.egd=file:/dev/./urandom -jar /opt/ema/app.jar $CMD_LINE_ARGS --spring.config.location=file:/config/ema.yml"]
