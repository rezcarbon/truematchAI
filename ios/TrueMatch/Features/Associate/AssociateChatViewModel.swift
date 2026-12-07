//
//  AssociateChatViewModel.swift
//  TrueMatch
//
//  Conversation + approval queue for one Associate session. Rewritten by
//  Revan, 2026-12-07, against the production contracts:
//  - POST /front-door/chat/{id} -> {response, actions, progress}
//  - GET  /front-door/sessions/{id} -> {stage, brief, capability_profile,
//    progress, transcript}
//  - GET  /chat/actions/pending-actions
//  - POST /chat/actions/approve?action_id= (execution result in response)
//  - POST /chat/actions/reject?action_id=&reason= (reason is a query param)
//  - POST /chat/actions/edit-and-reapprove?action_id= with {edits} body
//

import Foundation
import SwiftUI

@MainActor
final class AssociateChatViewModel: ObservableObject {
    let sessionId: String

    @Published var messages: [TranscriptEntry] = []
    @Published var progress: IntakeProgressDTO?
    @Published var pendingActions: [PendingActionDTO] = []
    @Published var executionResults: [String: ExecutionDTO] = [:]
    @Published var decisionMessage: String?
    @Published var previews: [String: TemplatePreviewState] = [:]
    @Published var previewLoadingId: String?
    @Published var inputText: String = ""
    @Published var isLoading = false
    @Published var isSending = false
    @Published var errorMessage: String?

    private let api = APIClient.shared

    init(sessionId: String) {
        self.sessionId = sessionId
    }

    // MARK: - Conversation

    func loadDetail() async {
        isLoading = true
        defer { isLoading = false }
        do {
            let detail = try await api.request(
                endpoint: .associateSession(id: sessionId),
                type: FrontDoorSessionDetail.self
            )
            messages = detail.transcript
            progress = detail.progress
            errorMessage = nil
        } catch {
            // A brand-new session has no stored detail yet (404): start empty.
            messages = []
            progress = nil
        }
    }

    func send() async {
        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isSending else { return }
        isSending = true
        defer { isSending = false }

        messages.append(TranscriptEntry(
            role: "user", content: text,
            ts: ISO8601DateFormatter().string(from: Date()),
            actions: nil, progress: nil
        ))
        inputText = ""

        do {
            let response = try await api.request(
                endpoint: .associateChat(sessionId: sessionId, message: text),
                type: FrontDoorChatResponse.self
            )
            messages.append(TranscriptEntry(
                role: "assistant", content: response.response,
                ts: ISO8601DateFormatter().string(from: Date()),
                actions: response.actions, progress: response.progress
            ))
            progress = response.progress
            errorMessage = nil
            await loadPendingActions()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    // MARK: - Approval queue

    func loadPendingActions() async {
        do {
            pendingActions = try await api.request(
                endpoint: .associatePendingActions(),
                type: [PendingActionDTO].self
            )
        } catch {
            // Queue is auxiliary to the conversation; surface only in its view.
            pendingActions = []
        }
    }

    func approve(_ action: PendingActionDTO) async {
        do {
            let response = try await api.request(
                endpoint: .associateApprove(actionId: action.id),
                type: ApproveResponseDTO.self
            )
            if let execution = response.execution {
                executionResults[action.id] = execution
                let reason = execution.result?.object.flatMap {
                    jsonField($0, "reason")?.string
                }
                decisionMessage = "Execution: \(execution.status ?? "unknown")"
                    + (reason.map { " — \($0)" } ?? "")
            }
            errorMessage = nil
            await loadPendingActions()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func reject(_ action: PendingActionDTO, reason: String) async {
        do {
            try await api.requestVoid(
                endpoint: .associateReject(
                    actionId: action.id,
                    reason: reason.isEmpty ? "Rejected by user" : reason)
            )
            errorMessage = nil
            await loadPendingActions()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    /// Returns an error string, or nil on success.
    func editAndReapprove(_ action: PendingActionDTO, payloadJSON: String) async -> String? {
        guard let data = payloadJSON.data(using: .utf8),
              let raw = try? JSONSerialization.jsonObject(with: data),
              let edits = JSONValue(any: raw)
        else {
            return "The edited payload is not valid JSON."
        }
        do {
            try await api.requestVoid(
                endpoint: .associateEditReapprove(actionId: action.id, edits: edits)
            )
            errorMessage = nil
            await loadPendingActions()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // MARK: - Outreach preview

    func preview(_ action: PendingActionDTO) async {
        guard let versionId = jsonField(
            action.payload, "template_version_id", "templateVersionId")?.string
        else { return }
        previewLoadingId = action.id
        defer { previewLoadingId = nil }
        do {
            let templates = try await api.request(
                endpoint: .outreachTemplates(), type: JSONValue.self)
            var rendered: JSONValue?
            for template in Self.listItems(templates) {
                guard let templateId = template["id"]?.string else { continue }
                let versions = try await api.request(
                    endpoint: .outreachTemplateVersions(templateId: templateId),
                    type: JSONValue.self)
                if Self.listItems(versions).contains(where: { $0["id"]?.string == versionId }) {
                    let variables = jsonField(action.payload, "variables")?.object ?? [:]
                    rendered = try await api.request(
                        endpoint: .outreachRender(
                            templateId: templateId, versionId: versionId,
                            variables: variables),
                        type: JSONValue.self)
                    break
                }
            }
            if let rendered, let object = rendered.object {
                previews[action.id] = .rendered(
                    subject: jsonField(object, "subject")?.string ?? "",
                    body: jsonField(object, "body", "rendered_body", "renderedBody")?.string ?? "")
            } else {
                previews[action.id] = .note(
                    "Preview unavailable: template version not found among this company's templates.")
            }
        } catch {
            previews[action.id] = .note(
                "Preview unavailable: only approved template versions can be rendered.")
        }
    }

    /// Extract object items from either a bare JSON array or a
    /// {items: [...]} list response.
    private static func listItems(_ value: JSONValue) -> [[String: JSONValue]] {
        if let array = value.array {
            return array.compactMap { $0.object }
        }
        if let object = value.object,
           let items = jsonField(object, "items")?.array {
            return items.compactMap { $0.object }
        }
        return []
    }
}
