
FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src

COPY src/Guidevault.Web/ ./src/Guidevault.Web/
RUN dotnet restore "src/Guidevault.Web/Guidevault.Web.csproj"
RUN --mount=type=secret,id=sixlabors_license_b64,required=true \
    base64 -d /run/secrets/sixlabors_license_b64 > /tmp/sixlabors.lic && \
    SixLaborsLicenseFile=/tmp/sixlabors.lic \
    dotnet publish "src/Guidevault.Web/Guidevault.Web.csproj" \
        -c Release \
        -o /app/publish \
        /p:UseAppHost=false && \
    rm -f /tmp/sixlabors.lic

# Each published candidate gets a different URL whenever its UI bytes change,
# even when the semantic version stays the same. Source index.html stays usable locally.
RUN set -eu; \
    webroot=/app/publish/wwwroot; \
    app_hash=$(sha256sum "$webroot/app.js" | cut -c1-16); \
    css_hash=$(sha256sum "$webroot/styles.css" | cut -c1-16); \
    sed -i "s|/app.js?v=[^\"]*|/app.js?v=$app_hash|g; s|/styles.css?v=[^\"]*|/styles.css?v=$css_hash|g" "$webroot/index.html"; \
    grep -Fq "/app.js?v=$app_hash" "$webroot/index.html"; \
    grep -Fq "/styles.css?v=$css_hash" "$webroot/index.html"

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS runtime
WORKDIR /app

ENV ASPNETCORE_URLS=http://+:5478
ENV ASPNETCORE_HTTP_PORTS=5478
ENV GUIDEVAULT_DATA=/data
ENV Guidevault__DataRoot=/data
ENV PAGEQUEST__DATA__ROOT=/data
ENV GUIDEVAULT_LIBRARY_PATH=/data/library
ENV PAGEQUEST_LIBRARY_PATH=/data/library

RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-eng \
    && command -v pdfinfo \
    && command -v pdftoppm \
    && command -v pdftocairo \
    && command -v tesseract \
    && rm -rf /var/lib/apt/lists/*

# CPU-only experimental vision runtime; weights are downloaded only on explicit use.
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv \
    && python3 -m venv /opt/guidevault-vision \
    && /opt/guidevault-vision/bin/pip install --no-cache-dir torch==2.7.1+cpu torchvision==0.22.1+cpu --index-url https://pypi.org/simple --extra-index-url https://download.pytorch.org/whl/cpu \
    && /opt/guidevault-vision/bin/pip install --no-cache-dir transformers==4.57.2 pillow==11.3.0 \
    && /opt/guidevault-vision/bin/python -c 'from pathlib import Path; import transformers.tokenization_utils_base as t; p=Path(t.__file__); s=p.read_text(); old="_config.model_type not in"; new="_config.get(\"model_type\") not in"; assert old in s or new in s, "Unexpected tokenizer source"; p.write_text(s.replace(old,new))' \
    && rm -rf /var/lib/apt/lists/*
COPY vision/visual_comprehension.py vision/editorial_regions.py vision/reading_plan.py vision/layout_discovery.py vision/recognition_benchmark.py vision/cover_ocr.py vision/florence_model.py vision/content_intelligence.py vision/publication_probe.py vision/publication_interpret.py vision/publication_metadata.py /opt/guidevault-vision/
RUN /opt/guidevault-vision/bin/python -m py_compile /opt/guidevault-vision/cover_ocr.py /opt/guidevault-vision/florence_model.py && test "$(/opt/guidevault-vision/bin/python /opt/guidevault-vision/cover_ocr.py --self-test)" = "guidevault-vision-deep-v7.1.3"
# Exercise the packaged CLI and verify OCR dependencies without downloading weights.
RUN /opt/guidevault-vision/bin/python -m py_compile /opt/guidevault-vision/content_intelligence.py \
    && /opt/guidevault-vision/bin/python -m py_compile /opt/guidevault-vision/publication_probe.py /opt/guidevault-vision/publication_interpret.py /opt/guidevault-vision/publication_metadata.py \
    && /opt/guidevault-vision/bin/python /opt/guidevault-vision/publication_metadata.py --help \
    && /opt/guidevault-vision/bin/python /opt/guidevault-vision/content_intelligence.py --help \
    && /opt/guidevault-vision/bin/python -c "from PIL import Image; import torch, torchvision, transformers; from transformers import Florence2ForConditionalGeneration, Qwen2ForCausalLM" \
    && tesseract --list-langs | grep -Fx eng \
    && test "$(/opt/guidevault-vision/bin/python /opt/guidevault-vision/cover_ocr.py --semantic-self-test)" = "guidevault-semantic-v7.2.2"
RUN mkdir -p /data/library

COPY --from=build /app/publish .

EXPOSE 5478
VOLUME ["/data"]

ENTRYPOINT ["dotnet", "Guidevault.Web.dll"]
