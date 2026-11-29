import { getChatGPTUser } from '../../chatgpt-auth';
import { getProfile, createProfile, updateProfile } from '../../../server/profile-store';
import { createAccountHandlers } from '../../../server/account-handler.mjs';

export const dynamic = 'force-dynamic';
const handlers = createAccountHandlers({
  getUser: getChatGPTUser,
  getProfile,
  createProfile,
  updateProfile,
});
export const GET = handlers.GET;
export const POST = handlers.POST;

export const PATCH = handlers.POST;
