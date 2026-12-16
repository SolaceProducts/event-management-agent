ARG BASE_IMAGE
FROM ${BASE_IMAGE}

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

ARG PLATFORM=linux_amd64

COPY tofu_1.13.10_amd64.apk /opt/ema/terraform
RUN apk --update add --allow-untrusted /opt/ema/terraform/tofu_1.13.10_amd64.apk

COPY .terraformrc $HOME/.terraformrc
RUN printf '#!/bin/ash\ntofu $*' > /opt/ema/terraform/terraform
RUN chmod +x /opt/ema/terraform/terraform
ENV PATH $PATH:/opt/ema/terraform

ARG SOLACE_PROVIDER_VERSION=1.4.3
ADD terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_${PLATFORM}.zip /opt/ema/terraform

RUN unzip /opt/ema/terraform/terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_${PLATFORM}.zip -d /opt/ema/terraform && \
    rm /opt/ema/terraform/terraform-provider-solacebroker_${SOLACE_PROVIDER_VERSION}_${PLATFORM}.zip

ARG GITHASH
ARG GITBRANCH
ARG BUILD_TIMESTAMP

ENV GITHASH="${GITHASH}" \
    GITBRANCH="${GITBRANCH}" \
    BUILD_TIMESTAMP="${BUILD_TIMESTAMP}"

# DATAGO-162526: interim mitigation for CVE-2026-114938 (Java4Shell). Turns off AVX-512 so the JVM can't use the
# vulnerable Base64 decoder. Set in JDK_JAVA_OPTIONS, not JAVA_OPTS, because users and Helm charts set their own
# JAVA_OPTS, which would replace it. Remove once the base image ships Java 25.0.5.1+4 or later.
ENV JDK_JAVA_OPTIONS="-XX:UseAVX=2"

# switch to the created user from root
USER $USER

ARG JAR_FILE
ADD ${JAR_FILE} app.jar

ENTRYPOINT [ "sh", "-c", "java $JAVA_OPTS -Djava.security.egd=file:/dev/./urandom -jar /opt/ema/app.jar $CMD_LINE_ARGS --spring.config.location=file:/config/ema.yml"]
