<?php
/**
 * Plugin Name: WP Plugin Agent probe (temporary)
 * Description: Added by /wp-plugin-agent:test on a local site and removed after the run. Safe to delete.
 *
 * measure.py copies this to mu-plugins and fills in the settings. It only acts on that run's own requests,
 * which send a random token. For "before" requests it loads the copy of the plugin without the change.
 */
( static function () {
	$settings = json_decode( base64_decode( '{{SETTINGS}}' ), true );
	$run      = json_decode( $_SERVER['HTTP_X_WP_AGENT'] ?? ( getenv( 'WP_AGENT' ) ?: '' ), true );
	if ( ! $settings || ! is_array( $run ) || ! hash_equals( $settings['token'], (string) ( $run['token'] ?? '' ) ) ) {
		return;
	}
	unset( $run['token'] );

	// Load files that were changed a moment ago, not PHP's cached copy.
	ini_set( 'opcache.validate_timestamps', '1' );
	ini_set( 'opcache.revalidate_freq', '0' );

	$folder = $settings['folders'][ $run['version'] ] . '/';
	if ( 'before' === $run['version'] ) {
		$swap = static fn( $file ) => $file === $settings['plugin'] ? $settings['before'] : $file;
		add_filter( 'option_active_plugins', static fn( $files ) => array_map( $swap, (array) $files ) );
		add_filter(
			'site_option_active_sitewide_plugins',
			static fn( $files ) => array_combine( array_map( $swap, array_keys( (array) $files ) ), (array) $files )
		);
		// Never save the swapped lists.
		add_filter( 'pre_update_option_active_plugins', static fn( $value, $old ) => $old, PHP_INT_MAX, 2 );
		add_filter( 'pre_update_site_option_active_sitewide_plugins', static fn( $value, $old ) => $old, PHP_INT_MAX, 2 );
	}

	// The plugin code that is running right now, as "file.php function()". Its own code goes before its vendor code.
	$where = static function () use ( $folder ) {
		$frames = debug_backtrace( DEBUG_BACKTRACE_IGNORE_ARGS );
		$vendor = '';
		foreach ( $frames as $i => $frame ) {
			if ( 0 !== strpos( $frame['file'] ?? '', $folder ) ) {
				continue;
			}
			$file  = substr( $frame['file'], strlen( $folder ) );
			$place = $file . ' ' . ( $frames[ $i + 1 ]['function'] ?? 'main' ) . '()';
			if ( 0 !== strpos( $file, 'vendor/' ) ) {
				return $place;
			}
			$vendor = $vendor ?: $place;
		}
		return $vendor;
	};

	$found = array( 'errors' => array(), 'queries' => array(), 'http' => array(), 'nested' => array() );
	$count = 0;
	$cpu   = static function () {
		$use = getrusage();
		return ( $use['ru_utime.tv_sec'] + $use['ru_stime.tv_sec'] ) * 1000 + ( $use['ru_utime.tv_usec'] + $use['ru_stime.tv_usec'] ) / 1000;
	};
	$cpu_start = $cpu();

	error_reporting( E_ALL );
	$previous = set_error_handler(
		static function ( $type, $message, $file = '', $line = 0 ) use ( &$found, &$previous, $folder, $where ) {
			$place = 0 === strpos( $file, $folder ) ? substr( $file, strlen( $folder ) ) . ':' . $line : $where();
			if ( $place && ( error_reporting() & $type ) ) {
				$found['errors'][ $place . ' ' . $message ] = true;
			}
			return $previous ? $previous( $type, $message, $file, $line ) : false;
		}
	);

	defined( 'SAVEQUERIES' ) || define( 'SAVEQUERIES', true );
	add_filter(
		'log_query_custom_data',
		static function ( $data, $query, $seconds ) use ( &$found, &$count, $where ) {
			++$count;
			$place = $where();
			if ( $place ) {
				$sql   = preg_replace( '/\s+/', ' ', trim( $query ) );
				$shape = preg_replace( array( "/'(?:[^'\\\\]|\\\\.)*'/", '/\b\d+\b/', '/\((?:\s*\?\s*,)+\s*\?\s*\)/' ), array( '?', '?', '(?)' ), $sql );
				$key   = $place . ' | ' . substr( $shape, 0, 300 );
				$found['queries'][ $key ]['ms'][] = round( $seconds * 1000, 1 );
				$found['queries'][ $key ]['sql'][] = md5( $sql );
			}
			return $data;
		},
		PHP_INT_MAX,
		3
	);

	add_filter(
		'pre_http_request',
		static function ( $answer, $args, $url ) use ( &$found, $where ) {
			$place = $where();
			if ( $place ) {
				$parts = wp_parse_url( $url );
				$own   = ( $parts['host'] ?? '' ) === wp_parse_url( home_url(), PHP_URL_HOST );
				$found['http'][] = array(
					'call'  => $place . ' | ' . ( $args['method'] ?? 'GET' ) . ' ' . ( $parts['host'] ?? '' ) . ( $parts['path'] ?? '' ),
					'waits' => $own && ! empty( $args['blocking'] ), // holds a PHP worker while it needs another one
				);
			}
			return $answer;
		},
		PHP_INT_MAX,
		3
	);

	// A hook that fires again while it is still running can be the start of an endless loop.
	add_action(
		'all',
		static function ( $hook ) use ( &$found ) {
			$depth = count( array_keys( $GLOBALS['wp_current_filter'], $hook, true ) );
			if ( $depth > max( 1, $found['nested'][ $hook ] ?? 0 ) ) {
				$found['nested'][ $hook ] = $depth;
			}
		}
	);

	register_shutdown_function(
		static function () use ( $settings, $run, &$found, &$count, $cpu, $cpu_start ) {
			$last            = error_get_last();
			$found['errors'] = array_keys( $found['errors'] );
			foreach ( $found['queries'] as &$query ) {
				$query = array( 'times' => count( $query['ms'] ), 'same' => max( array_count_values( $query['sql'] ) ), 'slowest' => max( $query['ms'] ) );
			}
			unset( $query );
			$record = $run + $found + array(
				'cpu'    => round( $cpu() - $cpu_start, 1 ),
				'memory' => round( memory_get_peak_usage( true ) / 1048576, 1 ),
				'limit'  => round( wp_convert_hr_to_bytes( ini_get( 'memory_limit' ) ) / 1048576 ),
				'count'  => $count,
				'fatal'  => $last && ( $last['type'] & ( E_ERROR | E_PARSE | E_CORE_ERROR | E_COMPILE_ERROR | E_USER_ERROR ) ) ? $last['message'] : '',
			);
			file_put_contents( $settings['log'], json_encode( $record, JSON_PARTIAL_OUTPUT_ON_ERROR ) . "\n", FILE_APPEND | LOCK_EX );
		}
	);
} )();
