// ---------------------------------------------------------------------------
//  Admin Express app -- separate session, routes, static serving
// ---------------------------------------------------------------------------

import express from 'express';
import session from 'express-session';
import path from 'path';
import fs from 'fs';
import {
  ADMIN_SESSION_SECRET,
  ADMIN_SESSION_MAX_AGE,
  ADMIN_USERNAME,
  ADMIN_PASSWORD,
  IS_LOCAL_DEV,
  TRUST_PROXY_FN,
} from './config';
import { SQLiteSessionStore } from './db';
import { helmetMiddleware, permissionsPolicyMiddleware, csrfOriginCheckSameOrigin } from './middleware/security';
import { errorHandler } from './middleware/errorHandler';
import adminRoutes from './routes/admin.routes';
import logger from './logger';

const adminApp = express();

// ---------------------------------------------------------------------------
//  Core middleware
// ---------------------------------------------------------------------------

adminApp.set('trust proxy', TRUST_PROXY_FN);
adminApp.use(helmetMiddleware);
adminApp.use(permissionsPolicyMiddleware);
adminApp.use(express.json());
adminApp.use(csrfOriginCheckSameOrigin);

// ---------------------------------------------------------------------------
//  Session (SQLite-backed, separate cookie name)
// ---------------------------------------------------------------------------

adminApp.use(
  session({
    store: new SQLiteSessionStore(),
    secret: ADMIN_SESSION_SECRET,
    resave: false,
    saveUninitialized: false,
    name: 'qbit_admin_sid',
    cookie: {
      httpOnly: true,
      secure: !IS_LOCAL_DEV,
      sameSite: 'lax',
      maxAge: ADMIN_SESSION_MAX_AGE,
    },
  })
);

// ---------------------------------------------------------------------------\n//  Startup: admin credentials are auto-managed in config.ts\n// ---------------------------------------------------------------------------\n// If ADMIN_USERNAME/PASSWORD are set via environment, those are used.\n// Otherwise, random credentials are auto-generated on first startup and persisted.\n// Check logs for auto-generated credentials on first deployment.

// ---------------------------------------------------------------------------
//  Routes
// ---------------------------------------------------------------------------

// Admin API routes (login, logout, sessions, users, devices, bans, claims)
adminApp.use('/api', adminRoutes);

// ---------------------------------------------------------------------------
//  Static files (admin UI built by Vite)
// ---------------------------------------------------------------------------

const adminStaticDir = path.join(__dirname, '..', 'static', 'admin');
if (fs.existsSync(adminStaticDir)) {
  adminApp.use(express.static(adminStaticDir));
  // SPA fallback. Express 5 (path-to-regexp v8) needs a named wildcard; {} makes it match / too.
  adminApp.get('/{*splat}', (_req, res) => {
    res.sendFile(path.join(adminStaticDir, 'index.html'));
  });
} else {
  adminApp.get('/', (_req, res) => {
    res.send('<p>Admin UI not built. Build the admin app and place output in backend/static/admin.</p>');
  });
}

// ---------------------------------------------------------------------------
//  Global error handler
// ---------------------------------------------------------------------------

adminApp.use(errorHandler);

export default adminApp;
