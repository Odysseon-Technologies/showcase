# EmotionLens AI

- **Repository:** https://github.com/mustafabhagat4/emotionlens-ai
- **Demo:** none hosted; runs locally
- **Attribution:** Mustafa Bhagat. MIT licence for the code. Uses third-party pretrained models with their own terms.

**Problem.** Exploring text, speech and facial-expression signals usually means stitching separate notebooks together.

**Solution.** A local-first dashboard with separate model providers and a confidence-weighted fusion baseline.

**Verified features.** API and model-provider tests pass; dashboard builds. Real model inference and the Docker setup were **not** run in this audit.

**Architecture.** React/TypeScript dashboard → FastAPI → lazy-loaded text, face and audio providers → fusion.

**Stack.** Python, FastAPI, Transformers, PyTorch, React, TypeScript, Vite, Docker.

**Demonstrate.** Follow the repository README; analyse a sentence first, then enable optional image and audio extras.

**Limitations.** The speech checkpoint is licensed for **non-commercial research only** and must not be shipped to a client. Outputs are uncertain estimates and must not be used for hiring, medical or other high-stakes decisions.

**Screenshots required.** Dashboard with a text result; live analysis view using a consenting person.

**Improvements.** Short demo video; verify real inference and Docker; replace the non-commercial speech model before any commercial use.
