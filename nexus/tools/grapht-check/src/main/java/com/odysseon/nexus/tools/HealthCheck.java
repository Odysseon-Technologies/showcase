package com.odysseon.nexus.tools;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import javax.inject.Inject;

import org.grouplens.grapht.Injector;
import org.grouplens.grapht.InjectorBuilder;

public final class HealthCheck {
    private final URI origin;
    private final HttpClient client;

    @Inject
    public HealthCheck(URI origin, HttpClient client) {
        this.origin = origin;
        this.client = client;
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) {
            throw new IllegalArgumentException("Supply the local NEXUS origin, for example http://127.0.0.1:8015");
        }

        InjectorBuilder builder = InjectorBuilder.create();
        builder.bind(URI.class).to(localOrigin(args[0]));
        builder.bind(HttpClient.class).to(HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(5))
                .build());

        try (Injector injector = builder.build()) {
            HealthCheck check = injector.getInstance(HealthCheck.class);
            check.verify("/health/live", "live");
            check.verify("/health/ready", "ready");
        }
    }

    private static URI localOrigin(String value) {
        URI origin = URI.create(value);
        String host = origin.getHost();
        boolean loopback = "localhost".equalsIgnoreCase(host) || "127.0.0.1".equals(host)
                || "[::1]".equals(host) || "::1".equals(host);
        if (!"http".equals(origin.getScheme()) || !loopback
                || origin.getUserInfo() != null || origin.getQuery() != null || origin.getFragment() != null
                || !(origin.getPath().isEmpty() || "/".equals(origin.getPath()))) {
            throw new IllegalArgumentException("Use a loopback HTTP origin without a path, query or fragment");
        }
        return origin;
    }

    private void verify(String path, String status) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(origin.resolve(path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
        String expected = "\\s*\\{\\s*\"status\"\\s*:\\s*\"" + status + "\"\\s*}\\s*";
        if (response.statusCode() != 200 || !response.body().matches(expected)) {
            throw new IOException(path + " did not report " + status + " (HTTP " + response.statusCode() + ")");
        }
        System.out.println(path + " " + status);
    }
}
