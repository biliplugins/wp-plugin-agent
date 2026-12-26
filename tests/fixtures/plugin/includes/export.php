<?php
function sample_forms_export_entries( $form_id ) {
	$entries = get_post_meta( $form_id, '_entries', true ); // '' when there are none.
	return count( $entries );
}
