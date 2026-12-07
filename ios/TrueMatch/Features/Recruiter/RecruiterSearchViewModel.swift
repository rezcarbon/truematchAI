//
//  RecruiterSearchViewModel.swift
//  TrueMatch
//
//  Manages candidate search with name/skills/status filtering and debounced
//  API calls for efficient search.
//

import Foundation
import SwiftUI
import Combine

@MainActor
final class RecruiterSearchViewModel: ObservableObject {
    @Published var searchText: String = ""
    @Published var selectedStage: PipelineStage?
    @Published var scoreMin: Double = 0
    @Published var scoreMax: Double = 100

    @Published var results: [RecruiterSearchResult] = []
    @Published var isSearching = false
    @Published var hasSearched = false
    @Published var errorMessage: String?
    @Published var searchHistory: [SearchHistory] = []

    @Published var savedSearches: [SavedSearch] = []
    @Published var sortOption: SearchResultSortOption = .relevance
    @Published var currentPage: Int = 1
    @Published var hasMoreResults: Bool = false
    @Published var favoriteResults: Set<String> = []

    private let api = APIClient.shared
    private var cancellables = Set<AnyCancellable>()
    private var searchTask: Task<Void, Never>?
    private var searchCursor: String?

    // MARK: - Types

    enum SearchResultSortOption: String, CaseIterable {
        case relevance = "Relevance"
        case scoreHighToLow = "Score (High to Low)"
        case scoreLowToHigh = "Score (Low to High)"
        case matchPercentage = "Match %"
        case recentlyAdded = "Recently Added"
    }

    struct SavedSearch: Identifiable, Codable {
        let id: String
        let name: String
        let query: String?
        let stage: String?
        let scoreMin: Double
        let scoreMax: Double
        let createdAt: Date

        init(
            name: String,
            query: String? = nil,
            stage: String? = nil,
            scoreMin: Double = 0,
            scoreMax: Double = 100
        ) {
            self.id = UUID().uuidString
            self.name = name
            self.query = query
            self.stage = stage
            self.scoreMin = scoreMin
            self.scoreMax = scoreMax
            self.createdAt = Date()
        }
    }

    // MARK: - Initialization

    init() {
        // Debounced search on text change
        $searchText
            .debounce(for: 0.5, scheduler: RunLoop.main)
            .sink { [weak self] _ in
                self?.searchTask?.cancel()
                self?.searchTask = Task {
                    await self?.performSearch()
                }
            }
            .store(in: &cancellables)
    }

    // MARK: - Search

    func performSearch() async {
        guard !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            results = []
            hasSearched = false
            return
        }

        isSearching = true
        defer { isSearching = false }
        hasSearched = true

        do {
            let request = SearchCandidatesRequest(
                query: searchText,
                skills: nil,
                experience: nil,
                location: nil,
                availabilityMin: nil
            )

            let response = try await api.request(
                endpoint: .recruiterSearchCandidates(request),
                type: SearchResultsResponse.self
            )

            await MainActor.run {
                self.results = response.results
                self.errorMessage = nil
            }
        } catch {
            TrueMatchLogger.log(.error, "Recruiter: search failed: \(error)")
            await MainActor.run {
                self.errorMessage = error.localizedDescription
                self.results = []
            }
        }
    }

    /// Manually trigger search.
    func search() async {
        await performSearch()
    }

    /// Clear search results.
    func clearSearch() {
        searchText = ""
        results = []
        hasSearched = false
        selectedStage = nil
        scoreMin = 0
        scoreMax = 100
        errorMessage = nil
    }

    // MARK: - Filters

    func setStageFilter(_ stage: PipelineStage?) {
        selectedStage = stage
        searchTask?.cancel()
        searchTask = Task {
            await self.performSearch()
        }
    }

    func setScoreRange(min: Double, max: Double) {
        scoreMin = min
        scoreMax = max
        searchTask?.cancel()
        searchTask = Task {
            await self.performSearch()
        }
    }

    // MARK: - Quick Actions

    func quickActionTapped(_ action: String, for result: RecruiterSearchResult) async {
        switch action {
        case "review":
            TrueMatchLogger.log(.info, "Opening CV for \(result.name)")
        case "schedule":
            TrueMatchLogger.log(.info, "Scheduling interview for \(result.name)")
        case "send_offer":
            TrueMatchLogger.log(.info, "Preparing offer for \(result.name)")
        default:
            break
        }
    }
}
