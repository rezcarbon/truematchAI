//
//  AssociateSessionsViewModel.swift
//  TrueMatch
//
//  Manages Associate chat sessions and conversation lifecycle.
//

import Foundation
import SwiftUI
import Combine

@MainActor
final class AssociateSessionsViewModel: ObservableObject {
    @Published var sessions: [AssociateSession] = []
    @Published var isLoading = false
    @Published var errorMessage: String?
    @Published var selectedSession: AssociateSession?

    private let api = APIClient.shared
    private var cancellables = Set<AnyCancellable>()

    func loadSessions() async {
        isLoading = true
        defer { isLoading = false }

        do {
            sessions = try await api.request(
                endpoint: .associateSessions(),
                type: [AssociateSession].self
            )
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
            TrueMatchLogger.log(.error, "Failed to load sessions: \(error)")
        }
    }

    func createNewSession() async -> AssociateSession? {
        do {
            let session = AssociateSession(
                id: UUID().uuidString,
                stage: "initial",
                updatedAt: Date(),
                messageCount: 0,
                transcript: []
            )
            sessions.insert(session, at: 0)
            selectedSession = session
            return session
        } catch {
            errorMessage = error.localizedDescription
            return nil
        }
    }

    func selectSession(_ session: AssociateSession) {
        selectedSession = session
    }
}

struct AssociateSession: Identifiable, Codable {
    let id: String
    var stage: String
    var updatedAt: Date
    var messageCount: Int
    var transcript: [AssociateMessage]
}

struct AssociateMessage: Identifiable, Codable {
    let id: String
    let role: String // "user" or "assistant"
    let content: String
    let actions: [AssociateAction]?
    let progress: AssociateProgress?
    let timestamp: Date
}

struct AssociateAction: Codable {
    let type: String
    let status: String
    let payload: [String: AnyCodable]?
}

struct AssociateProgress: Codable {
    let stage: String
    let percentComplete: Int
    let missingFields: [String]?
    let nextQuestion: String?
}

struct AnyCodable: Codable {
    let value: Any

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let intValue = try? container.decode(Int.self) {
            value = intValue
        } else if let stringValue = try? container.decode(String.self) {
            value = stringValue
        } else if let doubleValue = try? container.decode(Double.self) {
            value = doubleValue
        } else if let boolValue = try? container.decode(Bool.self) {
            value = boolValue
        } else {
            value = NSNull()
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch value {
        case let int as Int:
            try container.encode(int)
        case let string as String:
            try container.encode(string)
        case let double as Double:
            try container.encode(double)
        case let bool as Bool:
            try container.encode(bool)
        default:
            try container.encodeNil()
        }
    }
}
