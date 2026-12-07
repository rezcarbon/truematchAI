//
//  AssociateSessionsViewModel.swift
//  TrueMatch
//
//  Session list for the Agency Associate. Rewritten by Revan, 2026-12-07,
//  against the real GET /front-door/sessions contract ({sessions: [...]}).
//

import Foundation
import SwiftUI

@MainActor
final class AssociateSessionsViewModel: ObservableObject {
    @Published var sessions: [FrontDoorSessionSummary] = []
    @Published var isLoading = false
    @Published var errorMessage: String?
    @Published var outreachEnabled: Bool?

    private let api = APIClient.shared

    func load() async {
        isLoading = true
        defer { isLoading = false }
        do {
            let response = try await api.request(
                endpoint: .associateSessions(),
                type: FrontDoorSessionListResponse.self
            )
            sessions = response.sessions
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
        await loadCompany()
    }

    func loadCompany() async {
        do {
            let company = try await api.request(
                endpoint: .myCompany(),
                type: CompanyDTO.self
            )
            outreachEnabled = company.outreachEnabled
        } catch {
            // Kill-switch state is informational here; the server enforces it.
        }
    }

    func setOutreachEnabled(_ enabled: Bool) async {
        do {
            let company = try await api.request(
                endpoint: .setOutreachSwitch(enabled: enabled),
                type: CompanyDTO.self
            )
            outreachEnabled = company.outreachEnabled
        } catch {
            errorMessage = error.localizedDescription
            await loadCompany()
        }
    }
}
