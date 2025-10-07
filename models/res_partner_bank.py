# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client

class ResPartner(models.Model):
    _inherit = 'res.partner'
    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)