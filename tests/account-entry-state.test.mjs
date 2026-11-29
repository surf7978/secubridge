import {test} from 'node:test';
import assert from 'node:assert/strict';
import {accountEntryState} from '../frontend/account/server/account-entry-state.mjs';
test('guest must authenticate before membership is selected',()=>assert.equal(accountEntryState(null,null),'guest'));
test('registered account automatically sees returning member view',()=>assert.equal(accountEntryState({userId:'a'},{displayName:'A'}),'returning'));
test('authenticated account without a profile sees signup only',()=>assert.equal(accountEntryState({userId:'new'},null),'new'));
test('storage failure never routes a member to signup',()=>assert.equal(accountEntryState({userId:'a'},null,true),'unavailable'));
