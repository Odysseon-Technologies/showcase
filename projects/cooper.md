# Cooper

- **Repository:** https://github.com/mustafabhagat4/Cooper
- **Demo:** https://cooper-6i0h.onrender.com (free hosting; first load may be slow)
- **Attribution:** Mustafa Bhagat. Artwork and metadata from TMDB; this product uses the TMDB API but is not endorsed or certified by TMDB.

**Problem.** Popularity lists do not help someone who knows the mood they want but not the title.

**Solution.** Mood-led recommendations from a curated catalogue with runtime and format filters.

**Verified features.** Catalogue of 136 titles; ranking and collection tests; health endpoint; live site loads.

**Architecture.** Static HTML/CSS/JS → Python HTTP server (`server.py`) → ranker (`film_pulse.py`) over `catalog.json`; server-side TMDB proxy.

**Stack.** Python standard library, JavaScript, Render, GitHub Actions.

**Demonstrate.** Enter "A city at night. Less romance.", then "Make it calmer".

**Limitations.** Small curated catalogue. TMDB's free API is for non-commercial use; commercial use needs TMDB's agreement. The repository has no licence.

**Screenshots required.** Home, a recommendation dossier, a collection page.

**Improvements.** Add a licence; remove the personal local path from the README; broaden tests to the server routes.
