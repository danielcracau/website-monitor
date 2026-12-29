<?php
/**
 * Plugin Name: ITU Permalink Flush Endpoint
 * Description: Lets the external monitor re-save the permalink settings (flush rewrite rules)
 *              via one authenticated REST call. Same effect as clicking "Save Changes" on
 *              Settings -> Permalinks. Install as a must-use plugin: wp-content/mu-plugins/.
 * Version:     1.0
 *
 * Security model
 *  - Only users with the custom capability 'itu_flush_permalinks' may call it.
 *  - The plugin creates a role "Permalink Maintainer" that has ONLY that capability (+ read).
 *    Create a dedicated user with that role and give the monitor an Application Password
 *    for that user. If the password leaks, all it can do is flush rewrite rules.
 *  - Administrators get the capability too, so you can test with your own account.
 *  - Rate-limited to one flush per 60 seconds.
 *
 * Endpoint (use the ?rest_route= form – it works even when pretty permalinks are broken):
 *   POST https://it-u.at/?rest_route=/itu-maint/v1/flush-permalinks
 *   Authorization: Basic base64(user:application-password)
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const ITU_FLUSH_CAP  = 'itu_flush_permalinks';
const ITU_FLUSH_ROLE = 'permalink_maintainer';

// Create the minimal role once and grant admins the capability.
add_action( 'init', function () {
	if ( ! get_role( ITU_FLUSH_ROLE ) ) {
		add_role( ITU_FLUSH_ROLE, 'Permalink Maintainer', array( 'read' => true, ITU_FLUSH_CAP => true ) );
	}
	$admin = get_role( 'administrator' );
	if ( $admin && ! $admin->has_cap( ITU_FLUSH_CAP ) ) {
		$admin->add_cap( ITU_FLUSH_CAP );
	}
} );

add_action( 'rest_api_init', function () {
	register_rest_route( 'itu-maint/v1', '/flush-permalinks', array(
		'methods'             => 'POST',
		'permission_callback' => function () {
			return current_user_can( ITU_FLUSH_CAP );
		},
		'callback'            => function () {
			if ( get_transient( 'itu_flush_lock' ) ) {
				return new WP_REST_Response( array( 'flushed' => false, 'reason' => 'rate-limited' ), 429 );
			}
			set_transient( 'itu_flush_lock', 1, 60 );

			// Exactly what options-permalink.php does on "Save Changes":
			// rebuild rewrite rules and (hard=true) rewrite .htaccess / web.config.
			flush_rewrite_rules( true );

			$log   = get_option( 'itu_flush_log', array() );
			$log[] = gmdate( 'c' );
			update_option( 'itu_flush_log', array_slice( $log, -50 ), false );

			return new WP_REST_Response( array(
				'flushed'   => true,
				'structure' => get_option( 'permalink_structure' ),
				'time'      => gmdate( 'c' ),
				'count_log' => count( $log ),
			), 200 );
		},
	) );
} );
