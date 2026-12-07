//
//  APIEndpoints.swift
//  TrueMatch
//

import Foundation

// MARK: - HTTP Method

enum HTTPMethod: String {
    case GET
    case POST
    case PUT
    case DELETE
    case PATCH
}

// MARK: - API Endpoint

struct APIEndpoint {
    let path: String
    let method: HTTPMethod
    let queryItems: [URLQueryItem]?
    let body: (any Encodable)?

    var url: URL? {
        var components = URLComponents(
            url: AppConfiguration.API.baseURL,
            resolvingAgainstBaseURL: true
        )
        components?.path += "/\(AppConfiguration.API.apiVersion)/\(path)"
        components?.queryItems = queryItems
        return components?.url
    }

    init(
        path: String,
        method: HTTPMethod = .GET,
        queryItems: [URLQueryItem]? = nil,
        body: (any Encodable)? = nil
    ) {
        self.path = path
        self.method = method
        self.queryItems = queryItems
        self.body = body
    }
}

// MARK: - Endpoint Definitions

extension APIEndpoint {

    // MARK: Auth

    static func signup(_ request: SignUpRequest) -> APIEndpoint {
        APIEndpoint(path: "auth/signup", method: .POST, body: request)
    }

    static func login(_ request: LoginRequest) -> APIEndpoint {
        APIEndpoint(path: "auth/login", method: .POST, body: request)
    }

    /// Begin a Singpass OIDC flow. The server generates PKCE + state + nonce and
    /// returns the authorization URL; the client only opens it and relays the
    /// callback. Token exchange happens server-side.
    static var singpassInit: APIEndpoint {
        APIEndpoint(path: "auth/singpass/init", method: .GET)
    }

    static func singpassCallback(code: String, state: String) -> APIEndpoint {
        APIEndpoint(
            path: "auth/singpass/callback",
            method: .POST,
            body: SingpassCallbackRequest(code: code, state: state)
        )
    }

    static var refreshToken: APIEndpoint {
        APIEndpoint(path: "auth/refresh", method: .POST)
    }

    static var deleteSession: APIEndpoint {
        APIEndpoint(path: "auth/session", method: .DELETE)
    }

    // MARK: Assessments

    static func createAssessment(_ request: CreateAssessmentRequest) -> APIEndpoint {
        APIEndpoint(path: "assessments", method: .POST, body: request)
    }

    static func listAssessments(cursor: String? = nil) -> APIEndpoint {
        var items: [URLQueryItem] = []
        if let cursor = cursor {
            items.append(URLQueryItem(name: "cursor", value: cursor))
        }
        return APIEndpoint(path: "assessments", queryItems: items.isEmpty ? nil : items)
    }

    static func assessment(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)")
    }

    static func assessmentNarrative(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)/narrative")
    }

    static func assessmentTrajectory(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)/trajectory")
    }

    static func assessmentGovernance(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)/governance")
    }

    static func assessmentTraditional(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)/traditional")
    }

    static func assessmentComparison(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)/comparison")
    }

    static func deleteAssessment(id: String) -> APIEndpoint {
        APIEndpoint(path: "assessments/\(id)", method: .DELETE)
    }

    // MARK: Files

    static var uploadFile: APIEndpoint {
        APIEndpoint(path: "files/upload", method: .POST)
    }

    static func file(id: String) -> APIEndpoint {
        APIEndpoint(path: "files/\(id)")
    }

    static func deleteFile(id: String) -> APIEndpoint {
        APIEndpoint(path: "files/\(id)", method: .DELETE)
    }

    // MARK: Positions

    static var listPositions: APIEndpoint {
        APIEndpoint(path: "positions")
    }

    /// Candidates in a position's pipeline (recruiter view).
    static func positionPipeline(id: String) -> APIEndpoint {
        APIEndpoint(path: "ats/positions/\(id)/pipeline")
    }

    // MARK: Workspace (recruiter / admin)

    /// Record a hiring decision (drives the learning loop server-side).
    static func recordDecision(_ request: DecisionRequest) -> APIEndpoint {
        APIEndpoint(path: "decisions", method: .POST, body: request)
    }

    /// Start a JD simulation.
    static func startJDSimulation(_ request: JDSimRequest) -> APIEndpoint {
        APIEndpoint(path: "recruiters/jd-simulation", method: .POST, body: request)
    }

    /// Poll a JD simulation result.
    static func jdSimulation(id: String) -> APIEndpoint {
        APIEndpoint(path: "recruiters/jd-simulation/\(id)")
    }

    /// Recruiter performance metrics.
    static var recruiterMetrics: APIEndpoint {
        APIEndpoint(path: "ats/recruiter-metrics/")
    }

    /// Admin system metrics.
    static var adminMetrics: APIEndpoint {
        APIEndpoint(path: "admin/metrics")
    }

    /// Governance review queue.
    static func governanceReviews(status: String? = nil) -> APIEndpoint {
        let qi = status.map { [URLQueryItem(name: "status", value: $0)] }
        return APIEndpoint(path: "governance-reviews", queryItems: qi)
    }

    /// Approve / reject / escalate a governance review.
    static func approveGovernanceReview(id: String, _ request: ApproveReviewRequest) -> APIEndpoint {
        APIEndpoint(path: "governance-reviews/\(id)/approve", method: .POST, body: request)
    }

    /// Compliance system status (provenance + learning).
    static var complianceStatus: APIEndpoint {
        APIEndpoint(path: "compliance/system-status")
    }

    // MARK: CV Analysis (candidate) + resumes

    /// List the current user's resumes.
    static var listResumes: APIEndpoint {
        APIEndpoint(path: "files/resumes")
    }

    /// Multimodal intake: upload a resume PHOTO; the backend transcribes it
    /// with vision and creates a Resume.
    static var uploadResumeImage: APIEndpoint {
        APIEndpoint(path: "files/resume/image", method: .POST)
    }

    /// Start a CV gap analysis.
    static func startCVAnalysis(_ request: CVAnalysisStartRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/cv-analysis", method: .POST, body: request)
    }

    /// Poll a CV analysis result.
    static func cvAnalysis(id: String) -> APIEndpoint {
        APIEndpoint(path: "candidates/cv-analysis/\(id)")
    }

    /// Start a Capability Translation (ATS-legible rewrite + measured lift).
    static func startCapabilityTranslation(_ request: CapabilityTranslationStartRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/capability-translation", method: .POST, body: request)
    }

    /// Poll a capability translation result.
    static func capabilityTranslation(id: String) -> APIEndpoint {
        APIEndpoint(path: "candidates/capability-translation/\(id)")
    }

    /// Start a Transition Intelligence analysis (adjacent/higher roles + upskilling).
    static func startTransition(_ request: TransitionStartRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/transition-intelligence", method: .POST, body: request)
    }

    /// Poll a transition-intelligence result.
    static func transition(id: String) -> APIEndpoint {
        APIEndpoint(path: "candidates/transition-intelligence/\(id)")
    }

    /// Enable/disable quarterly re-assessment for an analysis (Phase 3).
    static func setTransitionTracking(id: String, _ request: TransitionTrackRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/transition-intelligence/\(id)/track", method: .POST, body: request)
    }

    /// Capability/readiness trajectory for a résumé (Phase 3 longitudinal view).
    static func transitionTrajectory(resumeId: String) -> APIEndpoint {
        APIEndpoint(path: "candidates/transition-intelligence/trajectory/by-resume/\(resumeId)")
    }

    // MARK: Decisions audit (recruiter)

    static var listDecisions: APIEndpoint {
        APIEndpoint(path: "decisions")
    }

    // MARK: Admin console

    static var adminUsers: APIEndpoint {
        APIEndpoint(path: "admin/users")
    }

    static var adminAudit: APIEndpoint {
        APIEndpoint(path: "admin/audit")
    }

    static var adminAnalytics: APIEndpoint {
        APIEndpoint(path: "admin/analytics")
    }

    static var adminComplianceReport: APIEndpoint {
        APIEndpoint(path: "admin/compliance/report")
    }

    static func position(id: String) -> APIEndpoint {
        APIEndpoint(path: "positions/\(id)")
    }

    static func createPosition(_ request: CreatePositionRequest) -> APIEndpoint {
        APIEndpoint(path: "positions", method: .POST, body: request)
    }

    // MARK: Decisions

    static func decision(id: String) -> APIEndpoint {
        APIEndpoint(path: "decisions/\(id)")
    }

    static func createDecision(_ request: CreateDecisionRequest) -> APIEndpoint {
        APIEndpoint(path: "decisions", method: .POST, body: request)
    }

    // MARK: Profile

    static var profile: APIEndpoint {
        APIEndpoint(path: "profile")
    }

    static func updateProfile(_ request: UpdateProfileRequest) -> APIEndpoint {
        APIEndpoint(path: "profile", method: .PUT, body: request)
    }

    // MARK: Push Notifications

    static func registerPushToken(token: String, platform: String = "ios") -> APIEndpoint {
        APIEndpoint(
            path: "profile/push/register",
            method: .POST,
            body: PushTokenRegistration(token: token, platform: platform)
        )
    }

    // MARK: Sync

    static func syncOfflineActions(request: SyncRequest) -> APIEndpoint {
        APIEndpoint(path: "sync/actions", method: .POST, body: request)
    }

    // MARK: Agent Control

    /// Fetch the current ingest queue (optionally filtered by status).
    static func agentQueue(status: String? = nil) -> APIEndpoint {
        let qi = status.map { [URLQueryItem(name: "status", value: $0)] }
        return APIEndpoint(path: "agents/queue", method: .GET, queryItems: qi)
    }

    static func agentQueueItem(id: String) -> APIEndpoint {
        APIEndpoint(path: "agents/queue/\(id)", method: .GET)
    }

    static func approveQueueItem(id: String, notes: String? = nil) -> APIEndpoint {
        APIEndpoint(path: "agents/queue/\(id)/approve", method: .POST,
                    body: QueueActionRequest(notes: notes))
    }

    static func rejectQueueItem(id: String, notes: String? = nil) -> APIEndpoint {
        APIEndpoint(path: "agents/queue/\(id)/reject", method: .POST,
                    body: QueueActionRequest(notes: notes))
    }

    static func reassignQueueItem(id: String, positionId: String, notes: String? = nil) -> APIEndpoint {
        APIEndpoint(path: "agents/queue/\(id)/reassign", method: .POST,
                    body: ReassignRequest(positionId: positionId, notes: notes))
    }

    /// Manually trigger an assessment from iOS.
    static func agentTrigger(_ request: AgentTriggerRequest) -> APIEndpoint {
        APIEndpoint(path: "agents/trigger", method: .POST, body: request)
    }

    /// Submit a JD draft for autonomous analysis.
    static func submitJDDraft(_ request: JDDraftRequest) -> APIEndpoint {
        APIEndpoint(path: "agents/jd/draft", method: .POST, body: request)
    }

    /// Fetch AI-improved JD suggestions for a position.
    static func jdSuggestions(positionId: String) -> APIEndpoint {
        APIEndpoint(path: "agents/jd/\(positionId)/suggestions", method: .GET)
    }

    // MARK: Recruiter Command Centre

    /// Fetch command centre data: tasks, positions, queue, activity feed.
    static var recruiterCommandCentre: APIEndpoint {
        APIEndpoint(path: "recruiter/command-centre", method: .GET)
    }

    /// Fetch the recruiter's pipeline (Kanban board data).
    static var recruiterPipeline: APIEndpoint {
        APIEndpoint(path: "recruiter/pipeline", method: .GET)
    }

    /// Search candidates by name, skills, or status.
    static func recruiterSearchCandidates(_ request: SearchCandidatesRequest) -> APIEndpoint {
        APIEndpoint(path: "recruiter/search", method: .POST, body: request)
    }

    /// Complete a task (approval, interview, offer).
    static func recruiterCompleteTask(taskId: String) -> APIEndpoint {
        APIEndpoint(path: "recruiter/tasks/\(taskId)/complete", method: .POST)
    }

    /// Advance a candidate to the next pipeline stage.
    static func recruiterAdvanceCandidate(candidateId: String) -> APIEndpoint {
        APIEndpoint(path: "recruiter/candidates/\(candidateId)/advance", method: .POST)
    }

    /// Move a candidate to a specific pipeline stage.
    static func recruiterMoveCandidate(candidateId: String, stage: String) -> APIEndpoint {
        APIEndpoint(path: "recruiter/candidates/\(candidateId)/move", method: .POST,
                    body: ["stage": stage])
    }

    /// Record an approve/reject/revisit decision for a candidate.
    static func recruiterRecordDecision(candidateId: String, _ request: RecordDecisionRequest) -> APIEndpoint {
        APIEndpoint(path: "recruiter/candidates/\(candidateId)/decision", method: .POST, body: request)
    }

    // MARK: Chat (conversational AI)

    /// Create a new chat session.
    static func createChatSession(_ request: CreateChatSessionRequest) -> APIEndpoint {
        APIEndpoint(path: "chat/sessions", method: .POST, body: request)
    }

    /// List the current user's chat sessions.
    static var listChatSessions: APIEndpoint {
        APIEndpoint(path: "chat/sessions", method: .GET)
    }

    /// Fetch a single session with its full message history.
    static func chatSession(id: String) -> APIEndpoint {
        APIEndpoint(path: "chat/sessions/\(id)", method: .GET)
    }

    /// Delete a chat session.
    static func deleteChatSession(id: String) -> APIEndpoint {
        APIEndpoint(path: "chat/sessions/\(id)", method: .DELETE)
    }

    /// Send a message to the role-aware agent (trailing slash matches the
    /// backend route to avoid a 307 redirect).
    static func sendChatMessage(_ request: ChatSendRequest) -> APIEndpoint {
        APIEndpoint(path: "chat/", method: .POST, body: request)
    }

    /// Stream the agent's reply token-by-token over SSE. Matches the backend
    /// route `/chat/{session_id}/message/stream`.
    static func streamChatMessage(sessionId: String, _ request: StreamChatRequest) -> APIEndpoint {
        APIEndpoint(path: "chat/\(sessionId)/message/stream", method: .POST, body: request)
    }

    // MARK: - Candidate Mode

    /// Fetch the current candidate's assessment results.
    static func candidateAssessment(candidateId: String) -> APIEndpoint {
        APIEndpoint(path: "candidates/\(candidateId)/assessment", method: .GET)
    }

    /// Fetch personalized job recommendations for the candidate.
    static func candidateJobRecommendations(candidateId: String, request: GetJobRecommendationsRequest) -> APIEndpoint {
        var queryItems: [URLQueryItem] = []
        if let limit = request.limit {
            queryItems.append(URLQueryItem(name: "limit", value: String(limit)))
        }
        if let offset = request.offset {
            queryItems.append(URLQueryItem(name: "offset", value: String(offset)))
        }
        return APIEndpoint(path: "candidates/\(candidateId)/jobs/recommendations", queryItems: queryItems)
    }

    /// Save a job recommendation.
    static func saveCandidateJob(candidateId: String, jobId: String, request: SaveJobRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/\(candidateId)/jobs/\(jobId)/save", method: .POST, body: request)
    }

    /// Reject a job recommendation.
    static func rejectCandidateJob(candidateId: String, jobId: String, request: RejectJobRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/\(candidateId)/jobs/\(jobId)/reject", method: .POST, body: request)
    }

    /// Fetch the candidate's applications and their statuses.
    static func candidateApplications(candidateId: String, request: GetApplicationsRequest) -> APIEndpoint {
        APIEndpoint(path: "candidates/\(candidateId)/applications", method: .GET)
    }

    /// Accept a job offer.
    static func candidateAcceptOffer(applicationId: String) -> APIEndpoint {
        APIEndpoint(path: "applications/\(applicationId)/offer/accept", method: .POST)
    }

    /// Decline a job offer.
    static func candidateDeclineOffer(applicationId: String) -> APIEndpoint {
        APIEndpoint(path: "applications/\(applicationId)/offer/decline", method: .POST)
    }

    // MARK: Learning & Feedback (Phase 1)

    /// Record hiring outcome for an assessment (drives the learning loop).
    static func recordAssessmentOutcome(assessmentId: String, _ request: RecordOutcomeRequest) -> APIEndpoint {
        APIEndpoint(path: "learning/assessment/\(assessmentId)/outcome", method: .POST, body: request)
    }

    /// Check if an outcome has been recorded for an assessment.
    static func assessmentFeedbackStatus(assessmentId: String) -> APIEndpoint {
        APIEndpoint(path: "learning/assessment/\(assessmentId)/feedback-status", method: .GET)
    }

    /// Fetch today's learning metrics (accuracy, precision, recall, calibration).
    static var learningMetricsToday: APIEndpoint {
        APIEndpoint(path: "learning/metrics/today", method: .GET)
    }

    // MARK: - Match Notifications (Transparency Feature)

    /// Get notification timeline for a specific match.
    static func matchNotifications(matchId: String) -> APIEndpoint {
        APIEndpoint(path: "candidate/matches/notifications/\(matchId)", method: .GET)
    }

    /// Get match details including persona info.
    static func candidateMatch(matchId: String) -> APIEndpoint {
        APIEndpoint(path: "candidate/matches/\(matchId)", method: .GET)
    }

    // MARK: - Privacy Preferences

    /// Get current privacy preferences.
    static var getPrivacyPreferences: APIEndpoint {
        APIEndpoint(path: "candidate/privacy-preferences", method: .GET)
    }

    /// Update privacy preferences (privacy level, blocked companies).
    static func updatePrivacyPreferences(_ request: UpdatePrivacyPreferencesRequest) -> APIEndpoint {
        APIEndpoint(path: "candidate/privacy-preferences", method: .PUT, body: request)
    }

    // MARK: - Job Filtering with Quality Thresholds

    /// Get job recommendations with filtering (quality threshold, work types).
    static func getJobsWithFilters(_ request: JobFilterRequest) -> APIEndpoint {
        var queryItems: [URLQueryItem] = []

        if let locations = request.locations {
            queryItems.append(URLQueryItem(name: "locations", value: locations.joined(separator: ",")))
        }
        if let matchScoreMin = request.matchScoreMin {
            queryItems.append(URLQueryItem(name: "matchScoreMin", value: String(matchScoreMin)))
        }
        if let workTypes = request.workTypes {
            queryItems.append(URLQueryItem(name: "workTypes", value: workTypes.joined(separator: ",")))
        }
        if let salaryMin = request.salaryMin {
            queryItems.append(URLQueryItem(name: "salaryMin", value: String(salaryMin)))
        }
        if let salaryMax = request.salaryMax {
            queryItems.append(URLQueryItem(name: "salaryMax", value: String(salaryMax)))
        }
        if let sortBy = request.sortBy {
            queryItems.append(URLQueryItem(name: "sortBy", value: sortBy))
        }
        if let sortOrder = request.sortOrder {
            queryItems.append(URLQueryItem(name: "sortOrder", value: sortOrder))
        }

        return APIEndpoint(
            path: "candidate/jobs/filtered",
            method: .GET,
            queryItems: queryItems.isEmpty ? nil : queryItems
        )
    }

    // MARK: - Associate (Front-Door Chat)

    static func associateSessions() -> APIEndpoint {
        APIEndpoint(path: "front-door/sessions", method: .GET)
    }

    static func associateSession(id: String) -> APIEndpoint {
        APIEndpoint(path: "front-door/sessions/\(id)", method: .GET)
    }

    static func associateChat(sessionId: String, message: String) -> APIEndpoint {
        struct Request: Encodable { let message: String }
        return APIEndpoint(path: "front-door/chat/\(sessionId)", method: .POST, body: Request(message: message))
    }

    static func associatePendingActions() -> APIEndpoint {
        APIEndpoint(path: "chat/actions/pending-actions", method: .GET)
    }

    static func associateApprove(actionId: String) -> APIEndpoint {
        APIEndpoint(path: "chat/actions/approve", method: .POST,
                    queryItems: [URLQueryItem(name: "action_id", value: actionId)])
    }

    static func associateReject(actionId: String, reason: String) -> APIEndpoint {
        APIEndpoint(path: "chat/actions/reject", method: .POST,
                    queryItems: [URLQueryItem(name: "action_id", value: actionId),
                                 URLQueryItem(name: "reason", value: reason)])
    }

    static func associateEditReapprove(actionId: String, edits: JSONValue) -> APIEndpoint {
        struct Body: Encodable { let edits: JSONValue }
        return APIEndpoint(path: "chat/actions/edit-and-reapprove", method: .POST,
                           queryItems: [URLQueryItem(name: "action_id", value: actionId)],
                           body: Body(edits: edits))
    }

    // MARK: - Associate (Outreach Templates, for approval previews)

    static func myCompany() -> APIEndpoint {
        APIEndpoint(path: "companies/me", method: .GET)
    }

    static func setOutreachSwitch(enabled: Bool) -> APIEndpoint {
        APIEndpoint(
            path: "companies/me/outreach-switch",
            method: .PATCH,
            body: JSONValue.object(["outreach_enabled": .bool(enabled)])
        )
    }

    static func outreachTemplates() -> APIEndpoint {
        APIEndpoint(path: "outreach/templates", method: .GET)
    }

    static func outreachTemplateVersions(templateId: String) -> APIEndpoint {
        APIEndpoint(path: "outreach/templates/\(templateId)/versions", method: .GET)
    }

    static func outreachRender(templateId: String, versionId: String, variables: [String: JSONValue]) -> APIEndpoint {
        struct Body: Encodable { let variables: [String: JSONValue] }
        return APIEndpoint(path: "outreach/templates/\(templateId)/versions/\(versionId)/render",
                           method: .POST, body: Body(variables: variables))
    }
}
