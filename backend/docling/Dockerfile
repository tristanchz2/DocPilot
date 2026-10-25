ARG DOCLING_BASE_IMAGE=quay.io/docling-project/docling-serve-cu128@sha256:1ed0b1ead0015e743cdeed794d2f0ad4d34151770de5ac26051b7693acf99c30
FROM ${DOCLING_BASE_IMAGE}

# Both packages provide the same Python module: remove the CPU distribution
# before installing GPU ORT. Pin a CUDA 12/cuDNN 9 build; ORT 1.31 requires
# CUDA 13 and cannot load its CUDA provider in this cu128 image.
RUN python -m pip uninstall -y onnxruntime onnxruntime-gpu \
    && python -m pip install --no-cache-dir onnxruntime-gpu==1.23.2 \
    && python -c "import onnxruntime as ort; assert 'CUDAExecutionProvider' in ort.get_available_providers()"

ENV DOCLING_DEVICE=cuda
