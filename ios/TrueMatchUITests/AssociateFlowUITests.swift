//
//  AssociateFlowUITests.swift
//  TrueMatchUITests
//
//  End-to-end smoke: log in as a recruiter and open the Associate tab.
//  Credentials arrive via TEST_RUNNER_ environment forwarding.
//

import XCTest

final class AssociateFlowUITests: XCTestCase {

    func testLoginAndOpenAssociate() throws {
        let env = ProcessInfo.processInfo.environment
        let email = env["TM_TEST_EMAIL"] ?? ""
        let password = env["TM_TEST_PASSWORD"] ?? ""
        XCTAssertFalse(email.isEmpty, "TM_TEST_EMAIL not provided")
        XCTAssertFalse(password.isEmpty, "TM_TEST_PASSWORD not provided")

        let app = XCUIApplication()
        app.launch()

        // A persisted session (Keychain) may skip the welcome screen.
        let earlyTab = app.tabBars.buttons["Associate"]
        if earlyTab.waitForExistence(timeout: 8) {
            // Already logged in — proceed directly.
        } else {
        // Welcome screen -> Log in
        let welcomeLogin = app.buttons["Log in"]
        XCTAssertTrue(welcomeLogin.waitForExistence(timeout: 20), "Welcome Log in button missing")
        welcomeLogin.tap()

        // Login form
        let emailField = app.textFields.firstMatch
        XCTAssertTrue(emailField.waitForExistence(timeout: 15), "Email field missing")
        emailField.tap()
        emailField.typeText(email)

        let passwordField = app.secureTextFields.firstMatch
        XCTAssertTrue(passwordField.waitForExistence(timeout: 10), "Password field missing")
        passwordField.tap()
        passwordField.typeText(password)

        // Submit: prefer an exact label match, else the first enabled button
        // that is not a text field companion.
        let submitByLabel = app.buttons["Log in"]
        let signInByLabel = app.buttons["Sign In"]
        if submitByLabel.exists && submitByLabel.isEnabled {
            submitByLabel.tap()
        } else if signInByLabel.exists && signInByLabel.isEnabled {
            signInByLabel.tap()
        } else {
            app.buttons.element(boundBy: 0).tap()
        }

        }

        // Dismiss the iCloud Keychain save-password prompt if it appears
        let notNow = app.buttons["Not Now"]
        if notNow.waitForExistence(timeout: 5) {
            notNow.tap()
        }

        // Recruiter tab bar with the Associate tab
        let associateTab = app.tabBars.buttons["Associate"]
        let appeared = associateTab.waitForExistence(timeout: 30)
        let shot1 = XCTAttachment(screenshot: app.screenshot())
        shot1.name = "After login"
        shot1.lifetime = .keepAlways
        add(shot1)
        XCTAssertTrue(appeared, "Associate tab did not appear after login")

        associateTab.tap()
        XCTAssertTrue(app.navigationBars["Associate"].waitForExistence(timeout: 10))

        let shot2 = XCTAttachment(screenshot: app.screenshot())
        shot2.name = "Associate tab"
        shot2.lifetime = .keepAlways
        add(shot2)
    }
}
