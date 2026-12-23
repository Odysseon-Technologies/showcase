# Model and data provenance

The demo’s industry packs and policy documents are first-party synthetic fixtures. They contain fictional workspace names and example.test contact addresses. No client data or external evaluation dataset is included.

Local model candidate is Qwen2.5-1.5B-Instruct-GGUF under Apache-2.0, official Qwen repository revision 91cad51170dc346986eccefdc2dd33a9da36ead9. The Q4_K_M file SHA-256 is 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e. The Windows CPU runtime is the MIT-licensed llama.cpp b13638 release. These binaries and weights are external prerequisites and are excluded from the source tree. [Qwen model card](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) · [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b13638)

The runtime sends synthetic session questions and up to four published tenant-scoped source chunks only to the configured loopback model. The model selects a source or proposes opening the booking form. Booking persistence remains in the explicit customer confirmation endpoint. Usage records store measured provider latency and reported token counts where present.

The Qwen3-4B-Instruct-2507 candidate uses Unsloth’s Q4_K_M quantization from revision a06e946bb6b655725eafa393f4a9745d460374c9. Both cards identify Apache-2.0. The 2,497,281,120-byte file has published SHA-256 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597. The Windows Vulkan runtime comes from the same llama.cpp b13638 release. [Qwen base model](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) · [Unsloth quantization](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF)
