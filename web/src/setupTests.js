// jest-dom adds custom jest matchers for asserting on DOM nodes.
// allows you to do things like:
// expect(element).toHaveTextContent(/react/i)
// learn more: https://github.com/testing-library/jest-dom
import '@testing-library/jest-dom';
import {configure} from "@testing-library/react";
// react-router v7 reads TextEncoder when it is imported; jest 27's jsdom
// has none (the PanelShell tests import the router).
import {TextDecoder, TextEncoder} from "util";

// How long findBy... and waitFor try before they give up. The default, one
// second, is two or three tries of a role query on a large page (each element
// it looks at is asked whether it is hidden, through jsdom's styles), and a
// busy machine or the CI runner did not get that far. It ends with the first
// try that succeeds, so a passing test takes no longer: the limits are there
// to end what hangs, not to time the page. Below a test's own limit: what was
// not found is said, not "exceeded timeout".
configure({asyncUtilTimeout: 10000});
jest.setTimeout(20000);

if (typeof global.TextEncoder === "undefined") {
    global.TextEncoder = TextEncoder;
    global.TextDecoder = TextDecoder;
}
