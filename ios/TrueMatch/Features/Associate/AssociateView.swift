//
//  AssociateView.swift
//  TrueMatch
//
//  Main Associate feature view with sessions, chat, and approvals.
//

import SwiftUI

struct AssociateView: View {
    @StateObject private var sessionsViewModel = AssociateSessionsViewModel()
    @Environment(\.trueMatchTheme) var theme
    @State private var showNewSession = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                HStack {
                    Text("Associate")
                        .font(theme.typography.headline)

                    Spacer()

                    Button(action: { showNewSession = true }) {
                        Image(systemName: "plus.circle.fill")
                            .font(.system(size: 20))
                            .foregroundColor(theme.colors.primary)
                    }
                }
                .padding(theme.spacing.md)

                if sessionsViewModel.isLoading {
                    ProgressView()
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                } else if sessionsViewModel.sessions.isEmpty {
                    VStack(spacing: theme.spacing.md) {
                        Image(systemName: "bubble.left")
                            .font(.system(size: 48))
                            .foregroundColor(.secondary)

                        Text("No conversations yet")
                            .font(theme.typography.body)

                        Button(action: { showNewSession = true }) {
                            Text("Start a new conversation")
                                .padding(.horizontal, theme.spacing.lg)
                                .padding(.vertical, theme.spacing.md)
                                .background(theme.colors.primary)
                                .foregroundColor(.white)
                                .cornerRadius(theme.cornerRadii.md)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Color(.systemGray6))
                } else {
                    List(sessionsViewModel.sessions) { session in
                        NavigationLink(destination: AssociateChatView(session: session, viewModel: sessionsViewModel)) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(session.stage.uppercased())
                                    .font(.caption)
                                    .foregroundColor(.secondary)

                                HStack {
                                    Text("Session \(session.id.prefix(8))")
                                        .font(theme.typography.body)

                                    Spacer()

                                    Text("\(session.messageCount) messages")
                                        .font(.caption)
                                        .foregroundColor(.secondary)
                                }

                                Text(session.updatedAt.formatted(date: .abbreviated, time: .shortened))
                                    .font(.caption2)
                                    .foregroundColor(.secondary)
                            }
                            .padding(.vertical, theme.spacing.sm)
                        }
                    }
                    .listStyle(.plain)
                }
            }
            .background(Color(.systemBackground))
            .onAppear {
                Task {
                    await sessionsViewModel.loadSessions()
                }
            }
            .alert("Error", isPresented: .constant(sessionsViewModel.errorMessage != nil)) {
                Button("OK") { sessionsViewModel.errorMessage = nil }
            } message: {
                Text(sessionsViewModel.errorMessage ?? "")
            }
        }
        .sheet(isPresented: $showNewSession) {
            VStack(spacing: theme.spacing.md) {
                Text("New Conversation")
                    .font(theme.typography.headline)

                Spacer()

                Button(action: {
                    Task {
                        await sessionsViewModel.createNewSession()
                        showNewSession = false
                    }
                }) {
                    Text("Start Chat")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, theme.spacing.md)
                        .background(theme.colors.primary)
                        .foregroundColor(.white)
                        .cornerRadius(theme.cornerRadii.md)
                }

                Button(action: { showNewSession = false }) {
                    Text("Cancel")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, theme.spacing.md)
                        .background(Color(.systemGray6))
                        .foregroundColor(theme.colors.primary)
                        .cornerRadius(theme.cornerRadii.md)
                }
            }
            .padding(theme.spacing.lg)
        }
    }
}

struct AssociateChatView: View {
    let session: AssociateSession
    let viewModel: AssociateSessionsViewModel

    @StateObject private var chatViewModel: AssociateChatViewModel
    @Environment(\.trueMatchTheme) var theme
    @State private var showApprovals = false

    init(session: AssociateSession, viewModel: AssociateSessionsViewModel) {
        self.session = session
        self.viewModel = viewModel
        _chatViewModel = StateObject(wrappedValue: AssociateChatViewModel(session: session))
    }

    var body: some View {
        VStack(spacing: 0) {
            VStack(spacing: theme.spacing.sm) {
                HStack {
                    VStack(alignment: .leading) {
                        Text(session.stage.uppercased())
                            .font(.caption)
                            .foregroundColor(.secondary)
                        Text("Session \(session.id.prefix(8))")
                            .font(theme.typography.body)
                    }

                    Spacer()

                    if !chatViewModel.pendingActions.isEmpty {
                        Button(action: { showApprovals = true }) {
                            VStack {
                                Image(systemName: "checkmark.circle.fill")
                                    .font(.system(size: 24))
                                Text("\(chatViewModel.pendingActions.count)")
                                    .font(.caption)
                            }
                            .foregroundColor(.orange)
                        }
                    }
                }
                .padding(theme.spacing.md)
            }
            .background(Color(.systemGray6))

            ScrollViewReader { proxy in
                ScrollView {
                    VStack(spacing: theme.spacing.md) {
                        ForEach(chatViewModel.messages) { message in
                            HStack(alignment: .top, spacing: theme.spacing.sm) {
                                if message.role == "assistant" {
                                    Image(systemName: "sparkles")
                                        .foregroundColor(theme.colors.primary)
                                        .frame(width: 24)
                                } else {
                                    Spacer()
                                        .frame(width: 24)
                                }

                                VStack(alignment: .leading, spacing: 4) {
                                    Text(message.content)
                                        .font(theme.typography.body)

                                    if let actions = message.actions, !actions.isEmpty {
                                        ForEach(actions, id: \.type) { action in
                                            Chip(label: "\(action.type): \(action.status)")
                                                .foregroundColor(action.status == "completed" ? .green : .orange)
                                        }
                                    }

                                    Text(message.timestamp.formatted(time: .shortened))
                                        .font(.caption2)
                                        .foregroundColor(.secondary)
                                }

                                if message.role == "user" {
                                    Spacer()
                                        .frame(width: 24)
                                }
                            }
                            .padding(theme.spacing.md)
                            .background(message.role == "assistant" ? Color(.systemGray6) : Color(.systemBlue).opacity(0.1))
                            .cornerRadius(theme.cornerRadii.md)
                            .id(message.id)
                        }
                    }
                    .padding(theme.spacing.md)
                    .onChange(of: chatViewModel.messages.count) { _ in
                        proxy.scrollTo(chatViewModel.messages.last?.id)
                    }
                }
            }

            VStack(spacing: theme.spacing.sm) {
                HStack(spacing: theme.spacing.sm) {
                    TextField("Type a message...", text: $chatViewModel.inputText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(chatViewModel.isLoading)

                    Button(action: {
                        Task {
                            await chatViewModel.sendMessage(chatViewModel.inputText)
                        }
                    }) {
                        Image(systemName: "paperplane.fill")
                            .foregroundColor(theme.colors.primary)
                    }
                    .disabled(chatViewModel.isLoading || chatViewModel.inputText.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                .padding(theme.spacing.md)
            }
            .background(Color(.systemBackground))
        }
        .sheet(isPresented: $showApprovals) {
            AssociateApprovalsView(chatViewModel: chatViewModel)
        }
    }
}

struct Chip: View {
    let label: String
    @Environment(\.trueMatchTheme) var theme

    var body: some View {
        Text(label)
            .font(.caption)
            .padding(.horizontal, theme.spacing.sm)
            .padding(.vertical, 4)
            .background(Color(.systemGray6))
            .cornerRadius(theme.cornerRadii.sm)
    }
}

struct AssociateApprovalsView: View {
    @ObservedObject var chatViewModel: AssociateChatViewModel
    @Environment(\.trueMatchTheme) var theme
    @Environment(\.dismiss) var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                HStack {
                    Text("Pending Actions")
                        .font(theme.typography.headline)
                    Spacer()
                    Button(action: { dismiss() }) {
                        Text("Done")
                            .foregroundColor(theme.colors.primary)
                    }
                }
                .padding(theme.spacing.md)

                if chatViewModel.pendingActions.isEmpty {
                    Text("No pending actions")
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                        .foregroundColor(.secondary)
                } else {
                    List(chatViewModel.pendingActions) { action in
                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            HStack {
                                Text(action.type.uppercased())
                                    .font(.caption)
                                    .foregroundColor(.secondary)
                                Spacer()
                                Text(action.status)
                                    .font(.caption)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(Color.orange.opacity(0.2))
                                    .cornerRadius(4)
                            }

                            HStack(spacing: theme.spacing.md) {
                                Button(action: {
                                    Task {
                                        await chatViewModel.approveAction(action.id)
                                    }
                                }) {
                                    Text("Approve")
                                        .frame(maxWidth: .infinity)
                                        .padding(.vertical, 8)
                                        .background(Color.green)
                                        .foregroundColor(.white)
                                        .cornerRadius(4)
                                }

                                Button(action: {
                                    Task {
                                        await chatViewModel.rejectAction(action.id, reason: "Rejected by user")
                                    }
                                }) {
                                    Text("Reject")
                                        .frame(maxWidth: .infinity)
                                        .padding(.vertical, 8)
                                        .background(Color.red)
                                        .foregroundColor(.white)
                                        .cornerRadius(4)
                                }
                            }
                        }
                        .padding(.vertical, theme.spacing.sm)
                    }
                    .listStyle(.plain)
                }
            }
        }
    }
}

#Preview {
    AssociateView()
        .environment(\.trueMatchTheme, TrueMatchTheme.preview)
}
