package com.odysseon.nexus.tools;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Locale;

import org.grouplens.grapht.graph.DAGNode;

public final class AppointmentWorkflow {
    private enum Screen { SCHEDULE, TODAY, WAITLIST }
    private record Stage(String id, String label, String description, String detail, Screen screen) {}
    private record Route(String type, String label) {}

    private AppointmentWorkflow() {}

    public static void main(String[] args) throws Exception {
        if (args.length != 1 && !(args.length == 2 && "--check".equals(args[1]))) {
            throw new IllegalArgumentException("Supply the workflow JSON output path and optionally --check");
        }

        Path output = Path.of(args[0]);
        String json = export(workflow());
        if (args.length == 2) {
            String current = Files.readString(output, StandardCharsets.UTF_8).replace("\r\n", "\n");
            if (!current.equals(json)) {
                throw new IllegalStateException("Appointment workflow JSON is out of date");
            }
            System.out.println("Appointment workflow JSON matches Grapht");
        } else {
            Files.writeString(output, json, StandardCharsets.UTF_8);
        }
    }

    private static DAGNode<Stage, Route> workflow() {
        var today = DAGNode.<Stage, Route>singleton(new Stage(
                "today", "Staff Today", "The team sees the current schedule and what changed.",
                "Today brings together upcoming appointments, open time, cancellations, attendance responses and customer messages that need a reply.",
                Screen.TODAY));
        var replacement = DAGNode.<Stage, Route>newBuilder(new Stage(
                "replacement", "Slot rebooked", "The customer accepts the offer and receives a new booking reference.",
                "When the customer confirms the offer, Schedule shows a new appointment at the released time. The original booking stays cancelled.",
                Screen.SCHEDULE))
                .addEdge(today, new Route("staff", "Replacement appointment"))
                .build();
        var waitlist = DAGNode.<Stage, Route>newBuilder(new Stage(
                "waitlist", "Waitlist", "The next matching customer has up to 10 minutes to claim the slot.",
                "A cancellation checks for a matching verified request. If a customer passes or the hold expires, the next eligible customer can receive an offer.",
                Screen.WAITLIST))
                .addEdge(replacement, new Route("step", "Offer accepted"))
                .addEdge(today, new Route("staff", "Offer or claim status"))
                .build();
        var reminders = DAGNode.<Stage, Route>newBuilder(new Stage(
                "reminders", "Reminder", "The customer can confirm attendance, change the time or cancel.",
                "NEXUS queues a reminder in the 24 hours before the visit. Staff can check attendance responses in Today. A confirmed cancellation can release the time to the waitlist.",
                Screen.TODAY))
                .addEdge(waitlist, new Route("step", "If cancelled"))
                .addEdge(today, new Route("staff", "Attendance and time changes"))
                .build();
        return DAGNode.<Stage, Route>newBuilder(new Stage(
                "booking", "Booking confirmed", "The appointment is reserved and added to the schedule.",
                "The booking enters Schedule after the customer confirms the held time. If they reschedule, the same booking keeps its reference.",
                Screen.SCHEDULE))
                .addEdge(reminders, new Route("step", "Up to 24h before"))
                .addEdge(waitlist, new Route("direct", "Direct cancellation"))
                .addEdge(today, new Route("staff", "Appointments, cancellations and gaps"))
                .build();
    }

    private static String export(DAGNode<Stage, Route> root) {
        // Grapht sorts dependencies first. Reverse that order for the left-to-right workflow.
        var ordered = new ArrayList<>(root.getSortedNodes());
        java.util.Collections.reverse(ordered);
        var nodes = new ArrayList<String>();
        var links = new ArrayList<String>();
        for (var node : ordered) {
            var stage = node.getLabel();
            nodes.add("    {\"id\": " + quote(stage.id()) + ", \"label\": " + quote(stage.label())
                    + ", \"description\": " + quote(stage.description())
                    + ", \"detail\": " + quote(stage.detail())
                    + ", \"screen\": " + quote(stage.screen().name().toLowerCase(Locale.ROOT)) + "}");
            for (var edge : node.getOutgoingEdges()) {
                var route = edge.getLabel();
                links.add("    {\"from\": " + quote(stage.id()) + ", \"to\": "
                        + quote(edge.getTail().getLabel().id()) + ", \"type\": " + quote(route.type())
                        + ", \"label\": " + quote(route.label()) + "}");
            }
        }
        return "{\n  \"nodes\": [\n" + String.join(",\n", nodes)
                + "\n  ],\n  \"links\": [\n" + String.join(",\n", links) + "\n  ]\n}\n";
    }

    private static String quote(String text) {
        return "\"" + text.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }
}
