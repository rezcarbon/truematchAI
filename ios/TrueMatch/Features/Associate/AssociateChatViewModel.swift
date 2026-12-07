//
//  AssociateChatViewModel.swift
//  TrueMatch
//
//  Manages Associate chat interactions, approvals, and action handling.
//

import Foundation
import SwiftUI
import Combine

@MainActor
final class AssociateChatViewModel: ObservableObject {
    @Published var currentSession: AssociateSession?
    @Published var messages: [AssociateMessage] = []
    @Published var pendingActions: [AssociatePendingAction] = []
    @Published var inputText: String = ""
    @Published var isLoading = false
    @Published var errorMessage: String?

    private let api = APIClient.shared
    private var cancellables = Set<AnyCancellable>()

    init(session: AssociateSession) {
        self.currentSession = session
        self.messages = session.transcript
        Task {
            await loadPendingActions()
        }
    }

    func sendMessage(_ text: String) async {
        guard let sessionId = currentSession?.id, !text.trimmingCharacters(in: .whitespaces).isEmpty else { return }

        isLoading = true
        defer { isLoading = false }

        do {
            let request = ["message": text]
            let response = try await api.request(
                endpoint: .associateChat(sessionId: sessionId, message: text),
                type: AssociateChatResponse.self
            )

            let assistantMessage = AssociateMessage(
                id: UUID().uuidString,
                role: "assistant",
                content: response.response,
                actions: response.actions,
                progress: response.progress,
                timestamp: Date()
            )

            messages.append(assistantMessage)
            if currentSession != nil {
                currentSession?.messageCount = messages.count
                currentSession?.transcript = messages
            }

            await loadPendingActions()
            inputText = ""
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func approveAction(_ actionId: String, payloadEdits: [String: Any]? = nil) async {
        isLoading = true
        defer { isLoading = false }

        do {
            try await api.requestVoid(
                endpoint: .associateApprove(actionId: actionId, payload: payloadEdits)
            )

            pendingActions.removeAll { $0.id == actionId }
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func rejectAction(_ actionId: String, reason: String) async {
        isLoading = true
        defer { isLoading = false }

        do {
            try await api.requestVoid(
                endpoint: .associateReject(actionId: actionId, reason: reason)
            )

            pendingActions.removeAll { $0.id == actionId }
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func editAndReapprove(_ actionId: String, edits: [String: Any]) async {
        isLoading = true
        defer { isLoading = false }

        do {
            try await api.requestVoid(
                endpoint: .associateEditReapprove(actionId: actionId, edits: edits)
            )

            pendingActions.removeAll { $0.id == actionId }
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func loadPendingActions() async {
        do {
            pendingActions = try await api.request(
                endpoint: .associatePendingActions(),
                type: [AssociatePendingAction].self
            )
        } catch {
            TrueMatchLogger.log(.error, "Failed to load pending actions: \(error)")
        }
    }
}

struct AssociateChatResponse: Codable {
    let response: String
    let actions: [AssociateAction]?
    let progress: AssociateProgress?
}

struct AssociatePendingAction: Identifiable, Codable {
    let id: String
    let type: String
    let status: String
    let payload: [String: AnyCodable]?
    let createdAt: Date
}
