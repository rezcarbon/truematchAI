//
//  AssociateView.swift
//  TrueMatch
//
//  Agency Associate: session list, conversation with structured ranking /
//  rescue results, and the approval inbox. Rewritten by Revan, 2026-12-07,
//  against the production API contracts (see AssociateModels.swift).
//

import SwiftUI

// MARK: - Root: session list

struct AssociateView: View {
    @StateObject private var viewModel = AssociateSessionsViewModel()
    @State private var path: [String] = []

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if viewModel.isLoading && viewModel.sessions.isEmpty {
                    ProgressView("Loading conversations…")
                } else if viewModel.sessions.isEmpty {
                    ContentUnavailableView(
                        "No conversations yet",
                        systemImage: "bubble.left.and.text.bubble.right",
                        description: Text("Start a new conversation with the Associate."))
                } else {
                    List(viewModel.sessions) { session in
                        NavigationLink(value: session.sessionId) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(session.title).font(.headline)
                                Text("\(session.stage) · \(session.messageCount) messages · \(String(session.updatedAt.prefix(10)))")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            .navigationTitle("Associate")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        path.append(UUID().uuidString)
                    } label: {
                        Label("New conversation", systemImage: "plus")
                    }
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        Task { await viewModel.load() }
                    } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                    }
                }
            }
            .navigationDestination(for: String.self) { sessionId in
                AssociateChatView(sessionId: sessionId)
            }
            .safeAreaInset(edge: .top, spacing: 0) {
                if let enabled = viewModel.outreachEnabled {
                    HStack(spacing: 8) {
                        Image(systemName: enabled ? "checkmark.circle.fill" : "octagon.fill")
                            .foregroundStyle(enabled ? Color.green : Color.red)
                        Text(enabled ? "Outreach enabled" : "Kill switch engaged — sends blocked")
                            .font(.caption)
                        Spacer()
                        Toggle("Outreach", isOn: Binding(
                            get: { enabled },
                            set: { newValue in
                                Task { await viewModel.setOutreachEnabled(newValue) }
                            }
                        ))
                        .labelsHidden()
                    }
                    .padding(.horizontal)
                    .padding(.vertical, 6)
                    .background(.ultraThinMaterial)
                }
            }
            .task { await viewModel.load() }
            .alert("Associate", isPresented: .constant(viewModel.errorMessage != nil)) {
                Button("OK") { viewModel.errorMessage = nil }
            } message: {
                Text(viewModel.errorMessage ?? "")
            }
        }
    }
}

// MARK: - Conversation

struct AssociateChatView: View {
    @StateObject private var viewModel: AssociateChatViewModel
    @State private var showingApprovals = false

    init(sessionId: String) {
        _viewModel = StateObject(wrappedValue: AssociateChatViewModel(sessionId: sessionId))
    }

    var body: some View {
        VStack(spacing: 0) {
            if let progress = viewModel.progress {
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(progress.stage.capitalized).font(.subheadline).bold()
                        Spacer()
                        Text("\(Int(progress.percentComplete))% complete")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    ProgressView(value: progress.percentComplete, total: 100)
                    if !progress.missingFields.isEmpty {
                        Text("Missing: \(progress.missingFields.joined(separator: ", "))")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                }
                .padding(10)
                Divider()
            }

            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    ForEach(viewModel.messages) { entry in
                        MessageRow(entry: entry)
                    }
                    if viewModel.isSending {
                        ProgressView().frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(12)
            }

            Divider()
            HStack(spacing: 8) {
                TextField("Message the Associate…", text: $viewModel.inputText, axis: .vertical)
                    .textFieldStyle(.roundedBorder)
                    .lineLimit(1...4)
                Button {
                    Task { await viewModel.send() }
                } label: {
                    Image(systemName: "arrow.up.circle.fill").font(.title2)
                }
                .disabled(viewModel.inputText.trimmingCharacters(in: .whitespaces).isEmpty || viewModel.isSending)
            }
            .padding(10)
        }
        .navigationTitle("Conversation")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    showingApprovals = true
                } label: {
                    Label("Approvals", systemImage: "checklist")
                        .badge(viewModel.pendingActions.count)
                }
            }
        }
        .sheet(isPresented: $showingApprovals) {
            ApprovalsView(viewModel: viewModel)
        }
        .task {
            await viewModel.loadDetail()
            await viewModel.loadPendingActions()
        }
        .alert("Associate", isPresented: .constant(viewModel.errorMessage != nil)) {
            Button("OK") { viewModel.errorMessage = nil }
        } message: {
            Text(viewModel.errorMessage ?? "")
        }
    }
}

private struct MessageRow: View {
    let entry: TranscriptEntry

    var body: some View {
        VStack(alignment: entry.role == "user" ? .trailing : .leading, spacing: 6) {
            HStack {
                if entry.role == "user" { Spacer() }
                Text(entry.content)
                    .padding(10)
                    .background(entry.role == "user" ? Color.blue : Color(.secondarySystemBackground))
                    .foregroundStyle(entry.role == "user" ? .white : .primary)
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                if entry.role != "user" { Spacer() }
            }
            if let actions = entry.actions, !actions.isEmpty {
                HStack(spacing: 4) {
                    ForEach(Array(actions.enumerated()), id: \.offset) { _, action in
                        Text("\(action.type): \(action.status)")
                            .font(.caption2)
                            .padding(.horizontal, 6).padding(.vertical, 2)
                            .background(Color(.tertiarySystemBackground))
                            .clipShape(Capsule())
                    }
                }
                ForEach(Array(actions.enumerated()), id: \.offset) { _, action in
                    if action.status == "completed", let result = action.result {
                        if action.type == "rank" {
                            RankResultView(result: result)
                        } else if action.type == "rescue_scan" {
                            RescueResultView(result: result)
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: entry.role == "user" ? .trailing : .leading)
    }
}

// MARK: - Structured results (live responses only)

private func familyRows(_ scores: [String: JSONValue]?) -> [(String, Double)] {
    guard let scores else { return [] }
    let labels: [String: String] = [
        "delivered_outcomes": "Delivered outcomes",
        "deliveredOutcomes": "Delivered outcomes",
        "trajectory": "Trajectory",
        "ownership_under_adversity": "Ownership under adversity",
        "ownershipUnderAdversity": "Ownership under adversity",
        "learning_velocity": "Learning velocity",
        "learningVelocity": "Learning velocity",
        "consistency": "Consistency",
    ]
    var seen = Set<String>()
    var rows: [(String, Double)] = []
    for (key, value) in scores {
        guard let number = value.number, let label = labels[key], !seen.contains(label) else { continue }
        seen.insert(label)
        rows.append((label, number <= 1 ? number * 100 : number))
    }
    return rows.sorted { $0.0 < $1.0 }
}

private struct FamilyScoresView: View {
    let scores: [String: JSONValue]?

    var body: some View {
        let rows = familyRows(scores)
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(rows, id: \.0) { label, pct in
                    HStack(spacing: 8) {
                        Text(label).font(.caption2).frame(width: 150, alignment: .leading)
                        ProgressView(value: pct, total: 100).tint(.green)
                        Text("\(Int(pct))").font(.caption2).frame(width: 26, alignment: .trailing)
                    }
                }
            }
        }
    }
}

private struct ClaimsView: View {
    let claims: [JSONValue]?

    var body: some View {
        if let claims, !claims.isEmpty {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(Array(claims.prefix(3).enumerated()), id: \.offset) { _, claim in
                    HStack(alignment: .top, spacing: 6) {
                        Text(claim.string ?? claim.object.flatMap { jsonField($0, "text")?.string } ?? "")
                            .font(.caption2)
                        if let tier = claim.object.flatMap({ jsonField($0, "tier")?.string }) {
                            Text(tier)
                                .font(.caption2).bold()
                                .padding(.horizontal, 4)
                                .background(Color(.tertiarySystemBackground))
                                .clipShape(Capsule())
                        }
                    }
                }
            }
        }
    }
}

private func displayName(_ entry: [String: JSONValue]) -> String {
    if let name = jsonField(entry, "candidate_name", "candidateName")?.string { return name }
    if let title = jsonField(entry, "candidate_title", "candidateTitle")?.string { return title }
    if let id = jsonField(entry, "candidate_id", "candidateId")?.string { return String(id.prefix(8)) }
    return "Candidate"
}

private struct RankResultView: View {
    let result: JSONValue

    var body: some View {
        let object = result.object ?? [:]
        let rankings = jsonField(object, "rankings")?.array ?? []
        let scored = jsonField(object, "scored_candidates", "scoredCandidates")?.number.map(Int.init) ?? rankings.count
        let pool = jsonField(object, "pool_mode", "poolMode")?.string
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Shortlist").font(.subheadline).bold()
                Spacer()
                Text("\(scored) scored\(pool == "company_pool" ? " · your pool" : pool == "global_fallback" ? " · global pool" : "")")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(Array(rankings.enumerated()), id: \.offset) { index, entryJSON in
                if let entry = entryJSON.object {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("\(index + 1). \(displayName(entry))").font(.subheadline).fontWeight(.medium)
                            Spacer()
                            if let score = jsonField(entry, "score")?.number {
                                Text("\(Int(score))").font(.subheadline).bold()
                            }
                        }
                        if jsonField(entry, "disqualified")?.bool == true {
                            Text("Disqualifier flagged\(jsonField(entry, "disqualify_reason", "disqualifyReason")?.string.map { ": \($0)" } ?? "")")
                                .font(.caption).foregroundStyle(.red)
                        }
                        FamilyScoresView(scores: jsonField(entry, "winner_signals", "winnerSignals")?.object.flatMap {
                            jsonField($0, "signal_family_scores", "signalFamilyScores")?.object
                        })
                        ClaimsView(claims: jsonField(entry, "winner_signals", "winnerSignals")?.object.flatMap {
                            jsonField($0, "claims")?.array
                        })
                        if let evaluations = jsonField(entry, "criterion_evaluations", "criterionEvaluations")?.array {
                            ForEach(Array(evaluations.enumerated()), id: \.offset) { _, evaluation in
                                if let ev = evaluation.object {
                                    let status = jsonField(ev, "status")?.string ?? ""
                                    Text("\(jsonField(ev, "criterion")?.string ?? "criterion"): \(status)")
                                        .font(.caption2)
                                        .foregroundStyle(status == "not_met" ? .red : .secondary)
                                }
                            }
                        }
                    }
                    .padding(.vertical, 2)
                    Divider()
                }
            }
        }
        .padding(10)
        .background(Color(.secondarySystemBackground))
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

private struct RescueResultView: View {
    let result: JSONValue

    var body: some View {
        let object = result.object ?? [:]
        let rescued = jsonField(object, "rescued")?.array ?? []
        if !rescued.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("Rejected-Pile Rescue").font(.subheadline).bold()
                    Spacer()
                    Text("\(jsonField(object, "scanned")?.number.map(Int.init) ?? rescued.count) scanned")
                        .font(.caption).foregroundStyle(.secondary)
                }
                ForEach(Array(rescued.enumerated()), id: \.offset) { _, entryJSON in
                    if let entry = entryJSON.object {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(displayName(entry)).font(.subheadline).fontWeight(.medium)
                                Spacer()
                                if let overall = jsonField(entry, "winner_overall", "winnerOverall")?.number {
                                    Text("winner \(Int(overall * 100))").font(.caption).bold()
                                }
                            }
                            if let failures = jsonField(entry, "filter_failures", "filterFailures")?.array {
                                ForEach(Array(failures.enumerated()), id: \.offset) { _, failure in
                                    if let f = failure.object {
                                        Text("Missed gate — \(jsonField(f, "criterion")?.string ?? "filter"): \(jsonField(f, "reason")?.string ?? "")")
                                            .font(.caption2).foregroundStyle(.secondary)
                                    }
                                }
                            }
                            FamilyScoresView(scores: jsonField(entry, "winner_family_scores", "winnerFamilyScores")?.object)
                            ClaimsView(claims: jsonField(entry, "top_evidence_claims", "topEvidenceClaims")?.array)
                        }
                        .padding(.vertical, 2)
                        Divider()
                    }
                }
            }
            .padding(10)
            .background(Color(.secondarySystemBackground))
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }
}

// MARK: - Approvals inbox

private struct ApprovalsView: View {
    @ObservedObject var viewModel: AssociateChatViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var rejecting: PendingActionDTO?
    @State private var rejectReason = ""
    @State private var editing: PendingActionDTO?
    @State private var editText = ""
    @State private var editError: String?

    var body: some View {
        NavigationStack {
            List {
                if let message = viewModel.decisionMessage {
                    Section {
                        Text(message).font(.caption)
                    }
                }
                if viewModel.pendingActions.isEmpty {
                    Text("No pending actions").foregroundStyle(.secondary)
                }
                ForEach(viewModel.pendingActions) { action in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(action.actionType).font(.subheadline).bold()
                            Spacer()
                            Text(String(action.createdAt.prefix(10)))
                                .font(.caption2).foregroundStyle(.secondary)
                        }
                        DisclosureGroup("Payload") {
                            Text(JSONValue.object(action.payload).prettyPrinted)
                                .font(.system(.caption2, design: .monospaced))
                                .textSelection(.enabled)
                        }
                        .font(.caption)

                        if let preview = viewModel.previews[action.id] {
                            switch preview {
                            case .rendered(let subject, let body):
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(subject).font(.caption).bold()
                                    Text(body).font(.caption)
                                    Text("The AI-assistant disclosure is appended when sent.")
                                        .font(.caption2).foregroundStyle(.secondary)
                                }
                            case .note(let note):
                                Text(note).font(.caption).foregroundStyle(.red)
                            }
                        }

                        HStack(spacing: 10) {
                            Button("Approve") {
                                Task { await viewModel.approve(action) }
                            }
                            .buttonStyle(.borderedProminent)
                            Button("Reject", role: .destructive) {
                                rejectReason = ""
                                rejecting = action
                            }
                            .buttonStyle(.bordered)
                            Button("Edit") {
                                editText = JSONValue.object(action.payload).prettyPrinted
                                editError = nil
                                editing = action
                            }
                            .buttonStyle(.bordered)
                            if jsonField(action.payload, "template_version_id", "templateVersionId") != nil {
                                Button(viewModel.previewLoadingId == action.id ? "Loading…" : "Preview") {
                                    Task { await viewModel.preview(action) }
                                }
                                .buttonStyle(.bordered)
                                .disabled(viewModel.previewLoadingId == action.id)
                            }
                        }
                        .font(.caption)
                    }
                    .padding(.vertical, 4)
                }
            }
            .navigationTitle("Approvals")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        Task { await viewModel.loadPendingActions() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                }
            }
            .alert("Reject action", isPresented: Binding(
                get: { rejecting != nil },
                set: { if !$0 { rejecting = nil } }
            )) {
                TextField("Reason", text: $rejectReason)
                Button("Reject", role: .destructive) {
                    if let action = rejecting {
                        Task { await viewModel.reject(action, reason: rejectReason) }
                    }
                    rejecting = nil
                }
                Button("Cancel", role: .cancel) { rejecting = nil }
            } message: {
                Text("The action will be marked rejected with your reason.")
            }
            .sheet(item: $editing) { action in
                NavigationStack {
                    VStack(alignment: .leading, spacing: 8) {
                        if let editError {
                            Text(editError).font(.caption).foregroundStyle(.red)
                        }
                        TextEditor(text: $editText)
                            .font(.system(.caption, design: .monospaced))
                            .padding(4)
                        Text("Saving applies the edit and re-approves the action as you.")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                    .padding(12)
                    .navigationTitle("Edit payload")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Cancel") { editing = nil }
                        }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Save & re-approve") {
                                Task {
                                    if let error = await viewModel.editAndReapprove(action, payloadJSON: editText) {
                                        editError = error
                                    } else {
                                        editing = nil
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
